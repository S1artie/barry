# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Owned geometry-only public contracts; no decoding acceptance runs."""
import ctypes as c
from dataclasses import FrozenInstanceError
import math
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import ImageChops
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))


from barry.native import NativeScanner, _RegionRecord, _ExecutionInfo, _native_selection
from fixtures import render

from barry.geometry import polygon_iou
from test_support import maximum_matching


class BoundaryCases:
    factory = None

    def setUp(self):
        self.scanner = self.factory()
        self.image, self.corners = render('9780201379625', 1.5, 17, validate=False,
                                          size=(281,211), center=(140,105))
        self.pixels = self.image.tobytes()

    def tearDown(self):
        if hasattr(self.scanner, 'close'): self.scanner.close()

    def find(self, **options):
        return self.scanner.find_regions_gray(self.pixels,281,211,281,**options)

    def test_invalid_options_including_booleans(self):
        for options in ({'budget_ms':True}, {'budget_ms':0}, {'budget_ms':1 << 64},
                        {'budget_ms':1.5}, {'max_regions':False}, {'max_regions':0},
                        {'max_regions':129}, {'max_regions':float('nan')}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError,'^invalid localization options$'):
                self.find(**options)

    def test_retired_algorithm_argument_is_not_a_fallback(self):
        for algorithm in ('tensor', 'scanline', 'boosted', 'legacy', None):
            with self.subTest(algorithm=algorithm), self.assertRaises(TypeError):
                self.find(algorithm=algorithm)

    def test_one_ms_still_validates_image_and_returns_explicit_deadline(self):
        for args, message in (((b'',0,1,1),'invalid image dimensions'),
                              ((b'',65536,1,65536),'invalid image dimensions'),
                              ((b'',10001,10000,10001),'invalid image dimensions'),
                              ((b'',3,2,2),'invalid stride'),
                              ((b'\0'*6,3,2,4),'image buffer too small')):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError,message):
                self.scanner.find_regions_gray(*args,budget_ms=1)
        result=self.find(budget_ms=1)
        self.assertEqual(result.regions,())
        self.assertFalse(result.complete)
        self.assertEqual(result.stop_reason,'deadline')
        self.assertTrue(math.isfinite(result.elapsed_ms) and result.elapsed_ms>=0)

    def test_owned_snapshot_padded_stride_and_blank_reset(self):
        result=self.find(budget_ms=1000)
        self.assertEqual(len(maximum_matching([[0] if polygon_iou(r.corners, self.corners) >= .5 else [] for r in result.regions], 1)), 1)
        self.assertIsInstance(result.regions,tuple)
        self.assertTrue(all(isinstance(r.corners,tuple) for r in result.regions))
        snapshot=tuple((r.left,r.top,r.right,r.bottom,r.corners) for r in result.regions)
        stride=290
        padded=b''.join(self.pixels[y*281:(y+1)*281]+(b'\x25'*9 if y<210 else b'') for y in range(211))
        repeated=self.scanner.find_regions_gray(padded,281,211,stride,budget_ms=1000)
        self.assertEqual(len(maximum_matching([[0] if polygon_iou(r.corners, self.corners) >= .5 else [] for r in repeated.regions], 1)), 1)
        blank=self.scanner.find_regions_gray(b'\xff'*(319*237),319,237,319,budget_ms=1000)
        self.assertEqual(blank.regions,())
        self.assertEqual(snapshot,tuple((r.left,r.top,r.right,r.bottom,r.corners) for r in result.regions))
        with self.assertRaises(FrozenInstanceError):result.complete=True
        with self.assertRaises(FrozenInstanceError):result.regions[0].left=0
        self.assertEqual(self.pixels,self.image.tobytes())

    def test_no_mutable_input_is_borrowed(self):
        with self.assertRaises(TypeError):
            self.scanner.find_regions_gray(bytearray(self.pixels),281,211,281,budget_ms=1)



@unittest.skipUnless(os.environ.get("BARRY_TEST_BACKEND") == "rust",
                     "Actual Rust localization requires BARRY_TEST_BACKEND=rust")
class NativeLocalizationBoundaryTests(BoundaryCases, unittest.TestCase):
    factory=NativeScanner

    def test_closed_scanner(self):
        self.scanner.close()
        with self.assertRaisesRegex(RuntimeError,'scanner is closed'):self.find()

    def test_wrapper_consumed_budget_reaches_c_with_original_entry(self):
        # C still validates/clears call state and returns current execution facts.
        # A consumed wrapper clock cannot purchase a fresh native budget.
        times=iter((10.,))
        with patch('barry.native.time.perf_counter',side_effect=lambda:next(times,10.1)):
            result=self.find(budget_ms=50)
        self.assertEqual(result.regions,())
        self.assertEqual(result.stop_reason,'deadline')
        self.assertAlmostEqual(result.elapsed_ms,100)

    def test_unlimited_native_completion_survives_late_wrapper_finalization(self):
        # The real native graph finishes; a later wrapper clock must not invent
        # a deadline for a caller that never requested a timeout.
        times=iter((10.,))
        with patch('barry.native.time.perf_counter',side_effect=lambda:next(times,10.2)):
            result=self.scanner.find_regions_gray(b'\xff',1,1,1)
        self.assertTrue(result.complete)
        self.assertEqual(result.stop_reason,'complete')
        self.assertEqual(result.regions,())
        self.assertAlmostEqual(result.elapsed_ms,200)

    def test_short_admission_budget_publishes_no_unfinished_view(self):
        result = self.scanner.find_regions_gray(b"\xff" * (80 * 60), 80, 60, 80,
                                                budget_ms=5, max_regions=32)
        self.assertFalse(result.complete)
        self.assertEqual(result.stop_reason, "deadline")
        self.assertEqual(result.regions, ())

    def test_c_capacity_preflight_and_independent_scalar_clearing(self):
        output=(_RegionRecord*1)()
        c.memset(c.addressof(output),0xa5,c.sizeof(output))
        before=bytes(output)
        count=c.c_size_t(999);complete=c.c_uint8(1);stop=c.c_uint32(999);elapsed=c.c_double(999)
        execution=_ExecutionInfo()
        pixels=c.c_char_p(self.pixels)
        selection = _native_selection(None)
        status=self.scanner._library.barry_find_regions_gray(self.scanner._handle,pixels,len(self.pixels),281,211,281,
            5000,selection,0.,32,output,1,c.byref(count),c.byref(complete),c.byref(stop),c.byref(elapsed),c.byref(execution))
        self.assertEqual(status,2)
        self.assertEqual(count.value,32)
        self.assertEqual((complete.value,stop.value,elapsed.value),(0,0,0))
        self.assertEqual(bytes(output),before)
        count.value=999;complete.value=1;elapsed.value=999
        status=self.scanner._library.barry_find_regions_gray(self.scanner._handle,pixels,len(self.pixels),281,211,281,
            50,selection,0.,32,output,1,c.byref(count),c.byref(complete),None,c.byref(elapsed),c.byref(execution))
        self.assertEqual(status,1)
        self.assertEqual((count.value,complete.value,elapsed.value),(0,0,0))


if __name__=='__main__':unittest.main()
