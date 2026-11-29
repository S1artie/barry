// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::{clock::perf_counter, execution::MatrixImage};

use super::geom::{cross, sub, Point};

const HALO: usize = 18;
const MAX_SPAN: usize = 224;
const MAX_AREA: usize = 30_000;
const MAX_DIAMETER: usize = 16;
const MIN_CONTRAST: i32 = 88;
const PAPER_SPREAD: i32 = 18;
const STRONG: u16 = 1 << 15;
const _: () = assert!(MAX_AREA < STRONG as usize);

/// Conservative source evidence for rejecting a learned line proposal, not a
/// DotCode locator. Only a small, flat-paper patch with fully observed compact
/// round ink can pass. A white-only, textured, ambiguous or clipped component
/// is not evidence, nor is a failed decode by any barcode family.
pub(crate) struct DotOnly {
    scratch: Option<Box<Scratch>>,
}

struct Scratch {
    tags: Vec<u8>,
    connected: [u16; MAX_DIAMETER*MAX_DIAMETER],
}

impl DotOnly {
    pub(crate) fn new() -> Self { Self { scratch: None } }

    /// Prove the entire small frame without treating a clipped component as
    /// quiet. When one patch is too large, use two overlapping halo patches.
    pub(crate) fn proves_frame(&mut self, image: MatrixImage<'_>, deadline: f64,
        remaining_pixels: &mut usize) -> bool {
        let width = image.width as usize;
        let height = image.height as usize;
        let quad = |x0: usize, y0: usize, x1: usize, y1: usize|
            [x0, y0, x1, y0, x1, y1, x0, y1].map(|value| value as f64);
        let fits = |w: usize, h: usize| w.max(h) <= MAX_SPAN && w * h <= MAX_AREA;
        if fits(width, height) {
            return self.proves(image, &quad(0, 0, width, height), deadline, remaining_pixels);
        }
        let split_x = width >= height;
        if split_x && fits(width.div_ceil(2) + HALO, height) {
            self.proves(image, &quad(0, 0, width / 2, height), deadline, remaining_pixels)
                && self.proves(image, &quad(width / 2, 0, width, height), deadline, remaining_pixels)
        } else if !split_x && fits(width, height.div_ceil(2) + HALO) {
            self.proves(image, &quad(0, 0, width, height / 2), deadline, remaining_pixels)
                && self.proves(image, &quad(0, height / 2, width, height), deadline, remaining_pixels)
        } else {
            false
        }
    }

    pub(crate) fn proves(&mut self, image: MatrixImage<'_>, corners: &[f64; 8],
                         deadline: f64, remaining_pixels: &mut usize) -> bool {
        if perf_counter() >= deadline || corners.iter().any(|v| !v.is_finite()) { return false; }
        let points = std::array::from_fn::<_,4,_>(|k| [corners[2*k],corners[2*k+1]]);
        let Some(edges) = Edges::new(points) else { return false; };
        let limit = [image.width as usize,image.height as usize];
        let mut low = [0;2];
        let mut high = [0;2];
        for a in 0..2 {
            let min = points.iter().map(|p| p[a]).reduce(f64::min).unwrap();
            let max = points.iter().map(|p| p[a]).reduce(f64::max).unwrap();
            low[a] = (min.floor() as usize).saturating_sub(HALO).min(limit[a]);
            high[a] = (max.ceil() as usize).saturating_add(HALO).min(limit[a]);
        }
        let w = high[0].saturating_sub(low[0]);
        let h = high[1].saturating_sub(low[1]);
        let area = w.saturating_mul(h);
        if w.min(h) < 7 || w.max(h) > MAX_SPAN || area > MAX_AREA || area > *remaining_pixels {
            return false;
        }
        *remaining_pixels -= area;
        let stride = image.stride as usize;
        let pixels = image.pixels.as_slice();
        let mut hist = [0u32;256];
        let line = |y| &pixels[(low[1]+y)*stride+low[0]..(low[1]+y)*stride+high[0]];
        for y in 0..h {
            if y%8 == 0 && perf_counter() >= deadline { return false; }
            for &v in line(y) { hist[v as usize] += 1; }
        }
        let median_target = area.div_ceil(2) as u32;
        let mut count = 0;
        let Some(paper) = hist.iter().position(|&n| {
            count += n;
            count >= median_target
        }) else { return false; };
        let paper = paper as i32;
        let light = paper >= 128;
        let sign = if light { 1 } else { -1 };
        let contrast = |v: u8| sign*(paper-i32::from(v));
        if hist.iter().enumerate().filter(|&(i,_)| contrast(i as u8).abs() <= PAPER_SPREAD)
            .map(|(_,n)| n).sum::<u32>()*5 < 3*area as u32 { return false; }
        let ink = if light {
            let Some(v) = hist.iter().position(|&n| n != 0) else { return false; };
            v
        } else {
            let Some(v) = hist.iter().rposition(|&n| n != 0) else { return false; };
            v
        };
        let tone = contrast(ink as u8);
        if tone < MIN_CONTRAST { return false; }
        let scratch = self.scratch.get_or_insert_with(|| Box::new(Scratch {
            tags: Vec::with_capacity(MAX_AREA), connected: [0;MAX_DIAMETER*MAX_DIAMETER],
        }));
        scratch.tags.resize(area,0);
        for y in 0..h {
            if y%8 == 0 && perf_counter() >= deadline { return false; }
            for (x,&value) in line(y).iter().enumerate() {
                let d = contrast(value);
                // Weak antialiased fringe is carried through connectivity. A
                // significant opposite ink cannot be explained by these disks.
                let tag = if d > PAPER_SPREAD { 1 + u8::from(d*3 >= tone) }
                    else if d < -PAPER_SPREAD { 4 } else { 0 };
                scratch.tags[y*w+x] = tag;
            }
        }
        let mut marked = 0;
        for y in 0..h {
            if y%4 == 0 && perf_counter() >= deadline { return false; }
            let sy = (low[1]+y) as f64 + 0.5;
            for x in 0..w {
                let n = y*w+x;
                if scratch.tags[n] == 0 || scratch.tags[n] == 3
                    || !edges.touches((low[0]+x) as f64+0.5,sy) { continue; }
                if scratch.tags[n] == 4 || !scratch.disk(n,w,h) { return false; }
                marked += 1;
            }
        }
        marked != 0 && perf_counter() < deadline
    }
}

impl Scratch {
    fn disk(&mut self, start: usize, w: usize, h: usize) -> bool {
        let mut head = 0;
        let mut tail = 1;
        self.connected[0] = start as u16;
        let mut left = w;
        let mut right = 0;
        let mut top = h;
        let mut bottom = 0;
        let mut area = 0;
        let mut strong = 0;
        if self.tags[start] == 2 { self.connected[0] |= STRONG; }
        self.tags[start] = 3;
        while head < tail {
            let item = self.connected[head];
            let n = (item & !STRONG) as usize;
            head += 1;
            let x = n%w;
            let y = n/w;
            if x == 0 || x+1 == w || y == 0 || y+1 == h { return false; }
            left = left.min(x); right = right.max(x);
            top = top.min(y); bottom = bottom.max(y);
            if right-left >= MAX_DIAMETER || bottom-top >= MAX_DIAMETER { return false; }
            area += 1;
            strong += usize::from(item & STRONG != 0);
            // Eight-connected fringes ensure a diagonal stroke doesn't
            // masquerade as a chain of isolated one-pixel components.
            for row in [n-w,n,n+w] {
                for q in row-1..=row+1 {
                    let tag = self.tags[q];
                    if tag == 4 { return false; }
                    if !(1..=2).contains(&tag) { continue; }
                    if tail == self.connected.len() { return false; }
                    self.tags[q] = 3;
                    self.connected[tail] = q as u16 | if tag == 2 { STRONG } else { 0 };
                    tail += 1;
                }
            }
        }
        let width = right-left+1;
        let height = bottom-top+1;
        let box_area = width*height;
        if width.min(height) < 5 || width.max(height)*4 > width.min(height)*5
            || area*100 < 53*box_area || area*100 > 88*box_area || strong*4 < area {
            return false;
        }
        // A rounded component must leave all four bounding corners on paper
        // and contain its center. This rejects square matrix modules, bars,
        // diagonal strokes and hollow spots even at a small pixel pitch.
        if [top*w+left,top*w+right,bottom*w+left,bottom*w+right].iter().any(|&q| self.tags[q] != 0)
            || self.tags[((top+bottom)/2)*w+(left+right)/2] != 3 {
            return false;
        }
        let cx = (left+right) as f64*0.5;
        let cy = (top+bottom) as f64*0.5;
        let mut xx = 0.;
        let mut yy = 0.;
        let mut xy = 0.;
        for &item in &self.connected[..tail] {
            let q = (item & !STRONG) as usize;
            let x = (q%w) as f64-cx;
            let y = (q/w) as f64-cy;
            xx += x*x; yy += y*y; xy += x*y;
        }
        // Equal principal variances, never just an axis-aligned bounding box.
        (xx-yy).powi(2)+4.*xy*xy <= (0.26*(xx+yy)).powi(2)
    }
}

struct Edges([[f64;3];4]);

impl Edges {
    fn new(points: [Point;4]) -> Option<Self> {
        let dirs = std::array::from_fn::<_,4,_>(|k| sub(points[(k+1)&3],points[k]));
        let winding = cross(dirs[0],dirs[1]).signum();
        let mut equations = [[0.;3];4];
        for i in 0..4 {
            if cross(dirs[i],dirs[(i+1)&3])*winding <= 0. { return None; }
            let [x,y] = points[i];
            let [u,v] = dirs[i];
            let len = u.hypot(v);
            if !len.is_finite() || len < 1. { return None; }
            let a = -winding*v/len;
            let b = winding*u/len;
            equations[i] = [a,b,-a*x-b*y];
        }
        Some(Self(equations))
    }

    #[inline]
    fn touches(&self, x: f64, y: f64) -> bool {
        // Include antialiased pixels touching an edge and small corner noise.
        self.0.iter().all(|&[a,b,c]| a*x+b*y+c >= -1.)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::image::BarryGray;

    #[test]
    fn only_complete_round_marks_prove_negative_linear_evidence() {
        const W: usize = 55;
        const H: usize = 40;
        const STRIDE: usize = W+3;
        let mut pixels = [255u8; (H-1)*STRIDE+W];
        for (cx,cy) in [(12isize,16isize),(26,13),(31,24)] {
            for y in -3..=3 {
                for x in -3..=3 {
                    if x*x+y*y <= 10 { pixels[(cy+y) as usize*STRIDE+(cx+x) as usize] = 0; }
                }
            }
        }
        fn image(pixels: &[u8]) -> MatrixImage<'_> {
            MatrixImage { pixels: BarryGray::new(pixels), width: W as i64, height: H as i64, stride: STRIDE as i64 }
        }
        let corners = [13.,11.,33.,11.,33.,23.,13.,23.];
        let mut scratch = DotOnly::new();
        let mut budget = 10*MAX_AREA;
        assert!(scratch.proves(image(&pixels),&corners,f64::INFINITY,&mut budget));
        assert!(budget < 10*MAX_AREA);
        assert!(!scratch.proves(image(&pixels),&corners,0.,&mut budget));
        let mut insufficient = 1;
        assert!(!scratch.proves(image(&pixels),&corners,f64::INFINITY,&mut insufficient));
        assert_eq!(insufficient,1);
        for v in &mut pixels { *v = 255-*v; }
        assert!(scratch.proves(image(&pixels),&corners,f64::INFINITY,&mut budget));
        for y in 0..15 { pixels[y*STRIDE+20..y*STRIDE+22].fill(255); }
        assert!(!scratch.proves(image(&pixels),&corners,f64::INFINITY,&mut budget));
    }
}
