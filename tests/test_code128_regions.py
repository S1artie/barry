# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent Code128 pixel fixtures exercise shared region consumers."""
from __future__ import annotations

from dataclasses import FrozenInstanceError
import math
import unittest

from PIL import Image, ImageDraw

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


from barry import Region
from barry.native import NativeScanner
from barry.geometry import polygon_iou
from linear_fixtures import code128_runs as encode_runs


SIZE=(1000,800)


def render(start=104,words=(33,34,35),*,angle=0,center=(500,400),checksum=None):
    runs=encode_runs(start,list(words),scale=3.,checksum=checksum)
    return render_runs(runs, angle=angle, center=center)


def render_runs(runs, *, angle=0, center=(500,400)):
    width=int(sum(runs));height=120;quiet=int(runs[0])
    tile=Image.new('L',(width,height+40),255);draw=ImageDraw.Draw(tile)
    cursor=0
    for index,length in enumerate(runs):
        if index%2:
            draw.rectangle((cursor,20,cursor+int(length)-1,20+height-1),fill=0)
        cursor+=int(length)
    radians=math.radians(angle);c,s=math.cos(radians),math.sin(radians)
    cx,cy=center;ox,oy=tile.width/2,tile.height/2
    image=tile.transform(SIZE,Image.Transform.AFFINE,
        (c,s,ox-c*cx-s*cy,-s,c,oy+s*cx-c*cy),resample=Image.Resampling.BICUBIC,fillcolor=255)
    corners=tuple(value for x,y in ((quiet,20),(width-quiet,20),(width-quiet,140),(quiet,140))
                  for value in (cx+c*(x-ox)-s*(y-oy),cy+s*(x-ox)+c*(y-oy)))
    return image,corners


def proposal(corners,*,height_scale=1.):
    points=list(zip(corners[::2],corners[1::2]));cx=sum(x for x,y in points)/4;cy=sum(y for x,y in points)/4
    u=((points[1][0]-points[0][0])/2,(points[1][1]-points[0][1])/2)
    v=((points[3][0]-points[0][0])*height_scale/2,(points[3][1]-points[0][1])*height_scale/2)
    q=tuple(value for a,b in ((-1,-1),(1,-1),(1,1),(-1,1)) for value in (cx+a*u[0]+b*v[0],cy+a*u[1]+b*v[1]))
    return Region(math.floor(min(q[::2])),math.floor(min(q[1::2])),math.ceil(max(q[::2])),math.ceil(max(q[1::2])),q)


class Code128RegionTests(unittest.TestCase):
    def setUp(self):
        self.decoder=NativeScanner()
        self.addCleanup(self.decoder.close)

    def decode(self,image,regions,**options):
        return self.decoder.decode_regions_gray(image.tobytes(),image.width,image.height,image.width,tuple(regions),**options)

    def test_rotated_and_reversed_body_has_observed_geometry(self):
        for angle in (0,37,123,180):
            with self.subTest(angle=angle):
                image,corners=render(angle=angle)
                result=self.decode(image,[proposal(corners,height_scale=.4)])
                self.assertEqual([(r.text,r.symbology) for r in result.barcodes],[('ABC','CODE_128')])
                record=result.barcodes[0]
                self.assertGreaterEqual(record.votes,2)
                self.assertGreaterEqual(polygon_iou(record.corners,corners),.80)
                self.assertEqual(result.localization_ms,0.)

    def test_code_sets_preserve_controls_unicode_and_leading_zeroes(self):
        for start,words,text in ((103,(64,74,100,100,65),'\x00\ná'),(105,(0,1,2,99),'00010299'),(104,(0,33,0),' A ')):
            with self.subTest(text=repr(text)):
                image,corners=render(start,words)
                result=self.decode(image,[proposal(corners)])
                self.assertEqual([(r.text,r.symbology) for r in result.barcodes],[(text,'CODE_128')])

    def test_overlapping_proposals_deduplicate_without_merging_distinct_copies(self):
        image,corners=render(center=(250,400));other,second=render(center=(750,400))
        from PIL import ImageChops
        image=ImageChops.darker(image,other)
        result=self.decode(image,[proposal(corners),proposal(corners,height_scale=.8),proposal(second)])
        self.assertEqual([r.text for r in result.barcodes],['ABC','ABC'])
        self.assertLess(result.barcodes[0].right,result.barcodes[1].left)
        self.assertGreaterEqual(polygon_iou(result.barcodes[0].corners,corners),.80)
        self.assertGreaterEqual(polygon_iou(result.barcodes[1].corners,second),.80)

    def test_checksum_and_single_physical_line_are_rejected(self):
        image,corners=render(checksum=0)
        self.assertEqual(self.decode(image,[proposal(corners)]).barcodes,())
        full,corners=render();single=Image.new('L',SIZE,255)
        single.paste(full.crop((0,400,SIZE[0],401)),(0,400))
        self.assertEqual(self.decode(single,[proposal(corners)]).barcodes,())

    def test_deadline_reuse_and_owned_exact_text(self):
        image,corners=render(103,(64,74,100,100,65))
        deadline=self.decode(image,[proposal(corners)],budget_ms=1)
        self.assertEqual((deadline.barcodes,deadline.stop_reason),((),'deadline'))
        first=self.decode(image,[proposal(corners)])
        self.assertEqual(first.barcodes[0].text,'\x00\ná')
        retained=first.barcodes[0]
        blank=Image.new('L',SIZE,255)
        self.assertEqual(self.decode(blank,[proposal(corners)]).barcodes,())
        self.assertEqual(retained.text,'\x00\ná')
        with self.assertRaises(FrozenInstanceError):retained.text='changed'


if __name__=='__main__':unittest.main()
