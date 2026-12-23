// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Shared Objective-C helpers, also imported by Swift through its bridging header.
#pragma once
@import Barry;
@import Foundation;
@import ImageIO;
@import CoreGraphics;

// Decode page zero at its original resolution, applying EXIF rotation/mirroring
// before measuring the analyzed raster. Composite transparent pixels over white.
static inline NSData * _Nullable readGrayImage(NSString * _Nonnull path,
                                              uint32_t * _Nonnull width, uint32_t * _Nonnull height) {
    NSURL *url = [NSURL fileURLWithPath:path];
    CGImageSourceRef source = CGImageSourceCreateWithURL((__bridge CFURLRef)url, NULL);
    if (!source) return nil;
    NSDictionary *properties = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(source, 0, NULL));
    NSUInteger w = [properties[(__bridge NSString *)kCGImagePropertyPixelWidth] unsignedIntegerValue];
    NSUInteger h = [properties[(__bridge NSString *)kCGImagePropertyPixelHeight] unsignedIntegerValue];
    if (!w || !h || w > 65535 || h > 65535 || w * h > 100000000) {
        CFRelease(source);
        return nil;
    }
    NSDictionary *options = @{
        (__bridge NSString *)kCGImageSourceCreateThumbnailFromImageAlways: @YES,
        (__bridge NSString *)kCGImageSourceCreateThumbnailWithTransform: @YES,
        (__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize: @(MAX(w, h))
    };
    CGImageRef image = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)options);
    CFRelease(source);
    if (!image) return nil;
    size_t columns = CGImageGetWidth(image), rows = CGImageGetHeight(image);
    if (!((columns == w && rows == h) || (columns == h && rows == w))) {
        CGImageRelease(image);
        return nil;
    }
    NSMutableData *gray = [NSMutableData dataWithLength:columns * rows];
    CGColorSpaceRef space = CGColorSpaceCreateDeviceGray();
    CGContextRef context = CGBitmapContextCreate(gray.mutableBytes, columns, rows, 8, columns,
                                                space, (CGBitmapInfo)kCGImageAlphaNone);
    CGColorSpaceRelease(space);
    if (!context) {
        CGImageRelease(image);
        return nil;
    }
    CGRect extent = CGRectMake(0, 0, columns, rows);
    CGContextSetGrayFillColor(context, 1, 1);
    CGContextFillRect(context, extent);
    CGContextDrawImage(context, extent, image);
    CGContextRelease(context);
    CGImageRelease(image);
    *width = (uint32_t)columns;
    *height = (uint32_t)rows;
    return gray;
}

static inline NSString * _Nonnull base64Bytes(const uint8_t * _Nonnull bytes, size_t count) {
    return [[NSData dataWithBytes:bytes length:count] base64EncodedStringWithOptions:0];
}

// Materialize independent values before reusing the heap array. Access only
// the active union member. Missing bytes/text are JSON null, not empty strings.
static inline NSDictionary<NSString *, id> * _Nonnull copyRead(const BarryBarcode * _Nonnull record) {
    BOOL hasText = YES;
    id payload = NSNull.null;
    NSMutableArray *packets = nil;
    switch (record->symbology) {
        case BARRY_DATA_MATRIX:
            hasText = record->dm_info.has_text;
            payload = base64Bytes(record->dm_payload, record->dm_payload_length);
            break;
#define BINARY_CASE(tag, field) case tag: \
            hasText = record->field.has_text; \
            payload = base64Bytes(record->field.payload, record->field.payload_length); \
            break
        BINARY_CASE(BARRY_PDF417, pdf417_info);
        BINARY_CASE(BARRY_AZTEC, aztec_info);
        BINARY_CASE(BARRY_MAXICODE, maxicode_info);
        BINARY_CASE(BARRY_DOTCODE, dotcode_info);
        BINARY_CASE(BARRY_HAN_XIN, han_xin_info);
#undef BINARY_CASE
        case BARRY_GS1_DATABAR: {
            const BarryDataBarInfo *info = &record->data_bar_info;
            packets = [NSMutableArray arrayWithCapacity:info->packet_count];
            for (size_t i = 0; i < info->packet_count; ++i) {
                BarryDataBarPacketSpan span = info->packets[i];
                [packets addObject:@{@"identifier": @(span.identifier),
                                     @"bytes": base64Bytes(info->packet_bytes + span.offset, span.length)}];
            }
            break;
        }
    }
    id text = NSNull.null;
    if (hasText) text = [[NSString alloc] initWithBytes:record->text length:record->text_length
                                             encoding:NSUTF8StringEncoding];
    NSMutableArray *corners = [NSMutableArray arrayWithCapacity:8];
    for (size_t i = 0; i < 8; ++i) [corners addObject:@(record->corners[i])];
    return @{@"symbology": @(record->symbology), @"text": text, @"payload": payload,
             @"packets": packets ?: (id)NSNull.null, @"corners": corners,
             @"bounds": @[@(record->left), @(record->top), @(record->right), @(record->bottom)]};
}
