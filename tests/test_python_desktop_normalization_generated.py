# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Generated normalization controls with independent retained codec/orientation oracles.

All generated pixels live only in TemporaryDirectory; camera inputs stay workspace-only.
"""
from pathlib import Path
import hashlib
import json
import struct
import tempfile
import unittest
import zlib
from PIL import Image, PngImagePlugin, TiffImagePlugin
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/barry-python-gui/src"))

from barry_gui.images import load_image


class GoldenNormalizationTests(unittest.TestCase):
    def test_retained_126_generated_mode_codec_orientation_controls(self):
        expected = json.loads((Path(__file__).parent / 'fixtures/python-desktop/normalization-golden.json').read_text())
        expected.pop("protected-photo")
        seen = set()
        with tempfile.TemporaryDirectory() as directory:
            OUT = Path(directory)

            def register(path, name=None):
                name = name or path.stem
                with self.subTest(name=name):
                    loaded = load_image(path, len(seen) + 1)
                    oracle = expected[name]
                    gray = loaded.frame.gray
                    self.assertEqual((gray.width, gray.height, gray.stride),
                                     (oracle['width'], oracle['height'], oracle['width']))
                    self.assertEqual(loaded.identity.normalized_sha256, oracle['normalized_sha256'])
                    self.assertEqual(loaded.identity.normalized_sha256, hashlib.sha256(gray.pixels).hexdigest())
                    self.assertEqual(loaded.identity.source_sha512, hashlib.sha512(path.read_bytes()).hexdigest())
                    seen.add(name)

            W, H = 17, 11
            rgb = Image.new('RGB', (W, H))
            rgb.putdata([((x*17+y*29)%256, (x*31+y*11)%256, (x*7+y*53)%256) for y in range(H) for x in range(W)])
            rgba = rgb.convert('RGBA')
            rgba.putalpha(Image.frombytes('L', (W,H), bytes([0,1,64,127,128,254,255][i%7] for i in range(W*H))))

            def save(name, image, suffix='png', **options):
                path=OUT/(name+'.'+suffix)
                image.save(path, **options)
                register(path,name)
                return path

            for mode in ['1','L','LA','RGB','RGBA','CMYK']:
                source = rgba if mode in ('LA','RGBA') else rgb
                image = source.convert(mode)
                save('mode-'+mode,image,'tiff')
                if mode!='CMYK': save('png-'+mode,image)
                if mode in ('L','RGB','CMYK'): save('jpeg-'+mode,image,'jpg',quality=93)
            for orientation in range(1,9):
                exif=Image.Exif(); exif[274]=orientation
                save('exif-jpeg-'+str(orientation),rgb,'jpg',exif=exif,quality=93,subsampling=2)
                save('exif-png-'+str(orientation),rgba,exif=exif)
            values=[-1024,-1,0,1,15,24,127,254,255,256,257,65535,2147483647]
            ints=[values[i%len(values)] for i in range(W*H)]
            save('signed-i32',Image.frombytes('I',(W,H),struct.pack('<'+'i'*len(ints),*ints)),'tiff')
            float_values=[float('nan'),float('-inf'),-1.5,0.0,0.9,1.9,127.8,254.9,255.0,256.5,float('inf')]
            floats=[float_values[i%len(float_values)] for i in range(W*H)]
            save('float32',Image.frombytes('F',(W,H),struct.pack('<'+'f'*len(floats),*floats)),'tiff')
            u16=[max(0,min(65535,value)) for value in ints]
            for mode, endian in [('I;16','<'),('I;16B','>')]:
                image=Image.frombytes(mode,(W,H),struct.pack(endian+'H'*len(u16),*u16))
                save('unsigned-'+mode.replace(';','-'),image,'tiff')
                if mode=='I;16':save('unsigned-png16',image)
            for alpha in [3,bytes(range(256))]:
                palette=Image.new('P',(W,H)); palette.putpalette([v for i in range(256) for v in (i,(i*37)%256,(i*91)%256)])
                palette.putdata([i%17 for i in range(W*H)])
                save('palette-'+('key' if isinstance(alpha,int) else 'table'),palette,transparency=alpha)
                if isinstance(alpha,int):
                    gif=save('first-gif',palette,'gif',transparency=alpha)
                    data=bytearray(gif.read_bytes()); pos=13+(3*(2**((data[10]&7)+1)) if data[10]&128 else 0)
                    while data[pos]==0x21:
                        pos+=2
                        while data[pos]:pos+=1+data[pos]
                        pos+=1
                    assert data[pos]==0x2c
                    data[6:10]=struct.pack('<HH',23,19); data[pos+1:pos+5]=struct.pack('<HH',3,4)
                    shifted=OUT/'offset-first-gif.gif';shifted.write_bytes(data);register(shifted)
            save('rgb-transparent-key',rgb,transparency=rgb.getpixel((0,0)))
            save('gray-transparent-key',rgb.convert('L'),transparency=0)
            for suffix in ['webp','avif']:
                save(suffix+'-rgb',rgb,suffix,lossless=True)
                save(suffix+'-rgba',rgba,suffix,lossless=True)
            for bitmap in [False,True]:
                save('ico-'+str(bitmap),rgba.resize((32,32)),'ico',sizes=[(16,16),(32,32)],bitmap_format='bmp' if bitmap else 'png')

            for bits in [555,565]:
                for topdown in [False,True]:
                    row_bytes=((W*2+3)//4)*4
                    rows=[]
                    for y in range(H):
                        packed=[((x+y)%32<<10)|((3 if x==0 else x+y)%32<<5)|((x*3+y)%32) if bits==555 else ((x+y)%32<<11)|((x*4+y)%64<<5)|((x*3+y)%32) for x in range(W)]
                        rows.append(struct.pack('<'+'H'*W,*packed)+bytes(row_bytes-W*2))
                    if not topdown:rows.reverse()
                    pixels=b''.join(rows)
                    masks=struct.pack('<III',0xf800,0x07e0,0x001f) if bits==565 else b''
                    dib=struct.pack('<IiiHHIIiiII',40,W,-H if topdown else H,1,16,3 if bits==565 else 0,len(pixels),0,0,0,0)
                    offset=14+len(dib)+len(masks)
                    name=f'bmp{bits}-{topdown}'; path=OUT/(name+'.bmp')
                    path.write_bytes(struct.pack('<2sIHHI',b'BM',offset+len(pixels),0,0,offset)+dib+masks+pixels);register(path)
                    if not topdown:
                        mask_stride=((W+31)//32)*4
                        and_mask=bytearray(mask_stride*H);and_mask[0]=128
                        ico_dib=bytearray(dib);ico_dib[8:12]=struct.pack('<i',H*2)
                        body=bytes(ico_dib)+masks+pixels+and_mask
                        path=OUT/(f'ico{bits}.ico');path.write_bytes(struct.pack('<HHH',0,1,1)+struct.pack('<BBBBHHII',W,H,0,0,1,16,len(body),22)+body);register(path)

            for magic,channels in [('P2',1),('P3',3),('P5',1),('P6',3),('P0CMYK',4),('PyCMYK',4),('PyRGBA',4),('PyP',1)]:
                maxima=[2,255,256,1023,65535] if magic in ('P5','P6') else [2,255,65535]
                for maximum in maxima:
                    samples=[(i*7+i//5)%(maximum+1) for i in range(W*H*channels)]
                    header=f'{magic}\n{W} {H}\n{maximum}\n'.encode()
                    if magic in ('P2','P3'):body=' '.join(map(str,samples)).encode()+b'\n'
                    else:body=bytes(samples) if maximum<256 else struct.pack('>'+'H'*len(samples),*samples)
                    path=OUT/(f'{magic}-{maximum}.ppm');path.write_bytes(header+body);register(path)
            for magic in ['P1','P4']:
                rows=[[int((x+y)%3==0) for x in range(W)] for y in range(H)]
                if magic=='P1':body=' '.join(str(value) for row in rows for value in row).encode()
                else:body=b''.join(bytes(sum((row[x+i] if x+i<W else 0)<<(7-i) for i in range(8)) for x in range(0,W,8)) for row in rows)
                path=OUT/(magic+'.pbm');path.write_bytes(f'{magic}\n{W} {H}\n'.encode()+body);register(path)
            for scale in [-1.0,-2.0,1.0]:
                data=[float((x*29+y*17)%300)-10.2 for y in reversed(range(H)) for x in range(W)]
                path=OUT/(f'pfm-{scale}.pgm');path.write_bytes(f'Pf\n{W} {H}\n{scale}\n'.encode()+struct.pack(('<' if scale<0 else '>')+'f'*len(data),*data));register(path)

            xmp=b'<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/>'
            for kind in ['text','ztext','itxt','iztext']:
                info=PngImagePlugin.PngInfo()
                if kind in ('text','ztext'):info.add_text('XML:com.adobe.xmp',xmp.decode(),zip=kind=='ztext')
                else:info.add_itxt('XML:com.adobe.xmp',xmp.decode(),zip=kind=='iztext')
                save('xmp-png-'+kind,rgb,pnginfo=info)
            exif=Image.Exif();exif[274]=1
            info=PngImagePlugin.PngInfo();info.add_itxt('XML:com.adobe.xmp',xmp.decode())
            save('xmp-exif-precedence',rgba,pnginfo=info,exif=exif)
            source=OUT/'jpeg-RGB.jpg';jpeg=source.read_bytes();packet=b'http://ns.adobe.com/xap/1.0/\0'+xmp
            path=OUT/'xmp-jpeg.jpg';path.write_bytes(jpeg[:2]+b'\xff\xe1'+struct.pack('>H',len(packet)+2)+packet+jpeg[2:]);register(path)
            for suffix in ['webp','avif']:
                save('xmp-'+suffix,rgba,suffix,lossless=True,xmp=xmp)
                save('xmp-exif1-'+suffix,rgba,suffix,lossless=True,xmp=xmp,exif=exif)
            for compression in ['raw','tiff_lzw','tiff_adobe_deflate','jpeg']:
                save('ycbcr-'+compression,rgb.convert('YCbCr'),'tiff',compression=compression)
                save('rgb-'+compression,rgb,'tiff',compression=compression)
            ifd=TiffImagePlugin.ImageFileDirectory_v2();ifd[700]=xmp
            save('xmp-tiff',rgb,'tiff',tiffinfo=ifd)

            packed=[]
            for y in range(H):
                values=[([0,1,15,16,24,254,255,256,257,4095][(x+y)%10]) for x in range(W)]
                row=bytearray()
                for x in range(0,W,2):
                    first=values[x];second=values[x+1] if x+1<W else 0
                    row.extend([first>>4,((first&15)<<4)|(second>>8)])
                    if x+1<W:row.append(second&255)
                packed.append(row)
            body=b''.join(packed);tags=[(256,4,1,W),(257,4,1,H),(258,3,1,12),(259,3,1,1),(262,3,1,1),(273,4,1,134),(277,3,1,1),(278,4,1,H),(279,4,1,len(body)),(284,3,1,1)]
            path=OUT/'packed12.tiff';path.write_bytes(b'II'+struct.pack('<HIH',42,8,len(tags))+b''.join(struct.pack('<HHII',*tag) for tag in tags)+struct.pack('<I',0)+body);register(path)

            def tiff(path,width,height,bits,samples,photo,compression,rows,blocks,extra=()):
                tags=[(256,4,[width]),(257,4,[height]),(258,3,[bits]*samples),(259,3,[compression]),(262,3,[photo]),(273,4,[0]*len(blocks)),(274,3,[1]),(277,3,[samples]),(278,4,[rows]),(279,4,list(map(len,blocks))),(284,3,[1]),*extra]
                tags.sort()
                encode=lambda kind,vals:struct.pack('<'+('H' if kind==3 else 'I')*len(vals),*vals)
                table_end=8+2+12*len(tags)+4
                cursor=table_end+sum(len(encode(kind,vals)) for _,kind,vals in tags if len(encode(kind,vals))>4)
                offsets=[]
                for block in blocks:offsets.append(cursor);cursor+=len(block)
                tags=[(tag,kind,offsets if tag==273 else vals) for tag,kind,vals in tags]
                output=bytearray(b'II*\0'+struct.pack('<IH',8,len(tags)));external=bytearray()
                for tag,kind,vals in tags:
                    output.extend(struct.pack('<HHI',tag,kind,len(vals)));encoded=encode(kind,vals)
                    if len(encoded)<=4:output.extend(encoded+bytes(4-len(encoded)))
                    else:output.extend(struct.pack('<I',table_end+len(external)));external.extend(encoded)
                output.extend(struct.pack('<I',0));output.extend(external)
                for block in blocks:output.extend(block)
                path.write_bytes(output)

            for sampling in [(1,1),(4,4)]:
                blocks=[]
                for top in [0,4]:
                    block=bytearray()
                    for row in range(0,min(4,7-top),sampling[1]):
                        for x in range(0,19,sampling[0]):
                            for dy in range(sampling[1]):
                                for dx in range(sampling[0]):block.append(((x+dx)*17+(top+row+dy)*29)%256)
                            block.extend([24,231])
                    blocks.append(b''.join(bytes([len(part)-1])+part for part in [block[i:i+128] for i in range(0,len(block),128)]))
                path=OUT/f'ycbcr-{sampling[0]}x{sampling[1]}.tiff'
                tiff(path,19,7,8,3,6,32773,4,blocks,[(530,3,list(sampling))])
                register(path, path.stem + '-edge')

            values=[float('nan'),float('-inf'),-2.,0.,0.99999999,1.99999999,127.99999999,254.99999999,255.,256.,float('inf')]
            body=struct.pack('<'+'f'*len(values),*values)
            tags=[(256,4,1,len(values)),(257,4,1,1),(258,3,1,32),(259,3,1,1),(262,3,1,1),(273,4,1,146),(277,3,1,1),(278,4,1,1),(279,4,1,len(body)),(284,3,1,1),(339,3,1,3)]
            path=OUT/'float32-boundaries.tiff';path.write_bytes(b'II'+struct.pack('<HIH',42,8,len(tags))+b''.join(struct.pack('<HHII',*tag) for tag in tags)+bytes(4)+body);register(path, path.name if path.stem == 'multiple-first' else None)
            W,H=17,11
            def chunk(kind,body):return struct.pack('>I',len(body))+kind+body+struct.pack('>I',zlib.crc32(kind+body)&0xffffffff)
            for kind,channels in [(2,3),(4,2),(6,4)]:
                levels=[0,1,255,256,257,32767,32768,65534,65535]
                rows=[]
                for y in range(H):
                    samples=[levels[(x+y*3+c*5)%len(levels)] for x in range(W) for c in range(channels)]
                    rows.append(b'\0'+struct.pack('>'+'H'*len(samples),*samples))
                path=OUT/f'png16-color-{kind}.png';path.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',W,H,16,kind,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b''));register(path, path.name if path.stem == 'multiple-first' else None)
            palette=Image.new('P',(W,H));palette.putpalette([v for i in range(256) for v in (i,(i*37)%256,(i*91)%256)]);palette.putdata([i%17 for i in range(W*H)])
            for compression in ['raw','tiff_lzw']:
                path=OUT/f'palette-{compression}.tiff';palette.save(path,compression=compression);register(path, path.name if path.stem == 'multiple-first' else None)
            first=Image.new('RGBA',(W,H));first.putdata([((x*17+y*29)%256,(x*31+y*11)%256,(x*7+y*53)%256,[0,1,64,127,128,254,255][(x+y)%7])for y in range(H)for x in range(W)])
            second=Image.new('RGBA',(W,H),(255,0,255,255))
            for suffix in ['gif','tiff','webp','avif']:
                path=OUT/f'multiple-first.{suffix}';first.save(path,save_all=True,append_images=[second],lossless=True,duration=50);register(path, path.name if path.stem == 'multiple-first' else None)
            xmp=b'<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="8"/>'
            for orientation in range(1,9):
                exif=Image.Exif();exif[274]=orientation
                path=OUT/f'avif-transform-{orientation}.avif';first.save(path,lossless=True,exif=exif,xmp=xmp);register(path, path.name if path.stem == 'multiple-first' else None)



        self.assertEqual(seen, set(expected))
        self.assertEqual(len(seen), 126)

    def test_retained_avif_xmp_regression_pixels(self):
        root = Path(__file__).parent / 'fixtures/python-desktop'
        for name in ('xmp-avif.avif', 'xmp-exif1-avif.avif'):
            with self.subTest(name=name):
                loaded = load_image(root / name, 1)
                self.assertEqual((loaded.frame.gray.width, loaded.frame.gray.height), (11, 17))
                self.assertEqual(loaded.identity.normalized_sha256,
                                 '6b4c7fd103699042d11efbc536ae96ccc4ee232bc8b56d8c5436780a224ffddd')


if __name__ == '__main__':
    unittest.main()
