// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::{clock::perf_counter, execution::MatrixImage};

use super::geom::{add, cross, mul, norm2, sub, Bounds, Fit, Map, Point};
use super::observe::signal;

pub(super) const CORE: usize = 80;
pub(super) const HALO: usize = 40;
const SPAN: usize = CORE + 2 * HALO;
const STORAGE: usize = SPAN * SPAN;
const BIN: usize = 8;
const BINS: usize = SPAN / BIN;
const EMPTY: u16 = u16::MAX;
const COMPONENT_LIMIT: usize = 2_048;

#[derive(Clone, Copy, Debug)]
pub(super) struct Seed {
    pub map: Map,
    pub origin: Point,
    pub pitch: f64,
    pub contrast: f64,
    pub polarity: f64,
}

#[derive(Clone, Copy)]
struct Blob { p: Point, diameter: f64, bright: bool, next: u16 }

#[derive(Clone, Copy)]
struct Run { start: u16, width: u8 }

/// Only the overlapping tile and its compact-component bank are thresholded.
/// No class map, visited map, or downscaled copy is kept for the full image.
pub(super) struct Tile {
    tags: Box<[u8]>,
    queue: Box<[Run]>,
    blobs: Vec<Blob>,
    bins: [u16; BINS * BINS],
    left: usize,
    top: usize,
    step: usize,
    pub len: usize,
}

impl Tile {
    pub(super) fn new() -> Self {
        Self { tags: vec![0; STORAGE].into_boxed_slice(),
            queue: vec![Run { start: 0, width: 0 }; STORAGE].into_boxed_slice(),
            blobs: Vec::with_capacity(COMPONENT_LIMIT), bins: [EMPTY; BINS * BINS],
            left: 0, top: 0, step: 1, len: 0 }
    }

    pub(super) fn read(&mut self, image: MatrixImage<'_>, core: [usize; 4], step: usize, deadline: f64) {
        self.len = 0;
        self.blobs.clear();
        self.left = core[0].saturating_sub(HALO * step);
        self.top = core[1].saturating_sub(HALO * step);
        self.step = step;
        let right = (core[2] + HALO * step).min(image.width as usize);
        let bottom = (core[3] + HALO * step).min(image.height as usize);
        let width = (right - self.left).div_ceil(step);
        let height = (bottom - self.top).div_ceil(step);
        let pitch = image.stride as usize;
        let pixels = image.pixels.as_slice();
        let mut hist = [0u32; 256];
        for y in (self.top..bottom).step_by(step) {
            if (y-self.top)%32 == 0 && perf_counter() >= deadline { return; }
            let line = &pixels[y*pitch+self.left..y*pitch+right];
            for &v in line.iter().step_by(step) { hist[v as usize] += 1; }
        }
        let n = width * height;
        let Some(t) = threshold(&hist, n) else { return; };
        for (iy, y) in (self.top..bottom).step_by(step).enumerate() {
            if iy%32 == 0 && perf_counter() >= deadline { return; }
            let line = &pixels[y*pitch+self.left..y*pitch+right];
            for (ix, &v) in line.iter().step_by(step).enumerate() {
                self.tags[iy*width+ix] = u8::from(v > t);
            }
        }
        self.bins.fill(EMPTY);
        for i in 0..n {
            if i%512 == 0 && perf_counter() >= deadline { return; }
            let polarity = self.tags[i];
            if polarity == 2 { continue; }
            self.queue[0] = take_run(&mut self.tags,width,i/width,i%width,polarity);
            let mut tail = 1;
            let mut head = 0;
            let mut area = 0;
            let (mut x0, mut y0, mut x1, mut y1) = (width, height, 0, 0);
            let (mut sx, mut sy) = (0, 0);
            // Border-touching and giant components must still be retired, but
            // need no moments. A foreground disk is separate from those areas.
            let mut compact = true;
            while head < tail {
                if head%512 == 0 && perf_counter() >= deadline { return; }
                let run = self.queue[head];
                let j = run.start as usize;
                let x = j%width;
                let y = j/width;
                let size = run.width as usize;
                let end = x+size;
                head += 1;
                if compact {
                    x0 = x0.min(x); x1 = x1.max(end-1); y0 = y0.min(y); y1 = y1.max(y);
                    sx += (x+end-1)*size/2; sy += y*size;
                    area += size;
                    compact = x0 != 0 && y0 != 0 && x1+1 < width && y1+1 < height
                        && x1-x0 < 48 && y1-y0 < 48;
                }
                for yy in [y.wrapping_sub(1),y+1] {
                    if yy >= height { continue; }
                    let row = yy*width;
                    let mut xx = x;
                    while xx < end {
                        if self.tags[row+xx] != polarity { xx += 1; continue; }
                        let connected = take_run(&mut self.tags,width,yy,xx,polarity);
                        xx = connected.start as usize-row+connected.width as usize;
                        self.queue[tail] = connected;
                        tail += 1;
                    }
                }
            }
            if !compact { continue; }
            let (w, h) = (x1-x0+1, y1-y0+1);
            if w.max(h) > 2*w.min(h) || area*10 < 5*w*h { continue; }
            if self.blobs.len() == COMPONENT_LIMIT { return; } // Uncontrolled texture.
            let p = [sx as f64/area as f64, sy as f64/area as f64];
            let bin = (p[1] as usize / BIN)*BINS + p[0] as usize / BIN;
            let index = self.blobs.len() as u16;
            self.blobs.push(Blob { p, diameter: (w+h) as f64 * 0.5,
                bright: polarity == 1, next: self.bins[bin] });
            self.bins[bin] = index;
        }
        if self.blobs.len() >= 7 { self.len = self.blobs.len(); }
    }

    fn source(&self, p: Point) -> Point {
        [self.left as f64 + 0.5 + p[0]*self.step as f64,
         self.top as f64 + 0.5 + p[1]*self.step as f64]
    }

    pub(super) fn center(&self, index: usize) -> Point { self.source(self.blobs[index].p) }

    fn neighborhood(&self, p: Point, radius: f64, mut visit: impl FnMut(usize, Blob)) {
        let bin = |n: f64| ((n / BIN as f64) as usize).min(BINS-1);
        for y in bin(p[1]-radius)..=bin(p[1]+radius) {
            for x in bin(p[0]-radius)..=bin(p[0]+radius) {
                let mut i = self.bins[y*BINS+x];
                while i != EMPTY {
                    let blob = self.blobs[i as usize];
                    visit(i as usize, blob);
                    i = blob.next;
                }
            }
        }
    }

    fn near(&self, center: Blob, p: Point, radius: f64) -> Option<(Blob, f64)> {
        let mut best = None;
        let mut score = radius*radius;
        self.neighborhood(p, radius, |_, blob| {
            if blob.bright != center.bright || blob.diameter < 0.46*center.diameter
                || blob.diameter > 1.9*center.diameter { return; }
            let d = norm2(sub(p, blob.p));
            if d < score { best = Some((blob, d)); score = d; }
        });
        best
    }

    pub(super) fn seed(&self, image: MatrixImage<'_>, index: usize, deadline: f64) -> Option<Seed> {
        const NEIGHBORS: usize = 12;
        let center = self.blobs[index];
        let mut nearest = [(usize::MAX, f64::INFINITY); NEIGHBORS];
        let range = 3.0*center.diameter + 0.5;
        self.neighborhood(center.p, range, |j, blob| {
            if j == index || center.bright != blob.bright || blob.diameter < 0.48*center.diameter
                || blob.diameter > 1.9*center.diameter { return; }
            let d = norm2(sub(blob.p, center.p));
            if d > range*range || d < center.diameter*center.diameter { return; }
            if let Some(k) = nearest.iter().position(|&(_, old)| d < old) {
                nearest.copy_within(k..NEIGHBORS-1, k+1);
                nearest[k] = (j, d);
            }
        });
        let len = nearest.iter().take_while(|&&(j, _)| j != usize::MAX).count();
        let origin = self.source(center.p);
        let mut best = None;
        let mut best_score = 0.;
        for (start, &(j, da)) in nearest[..len].iter().enumerate() {
            if perf_counter() >= deadline { return None; }
            let a = sub(self.blobs[j].p, center.p);
            for &(k, db) in &nearest[start+1..len] {
                if db > 2.6*da { break; }
                let b = sub(self.blobs[k].p, center.p);
                if cross(a,b).powi(2) < 0.42*da*db { continue; }
                let ax = mul(add(a, b), 0.5);
                let mut ay = mul(sub(a, b), 0.5);
                if cross(ax, ay) < 0. { ay = mul(ay, -1.); }
                let px = norm2(ax).sqrt();
                let py = norm2(ay).sqrt();
                let pitch = (px + py)*0.5;
                if px.max(py) > 1.75*px.min(py) || pitch*(self.step as f64) < 1.45
                    || center.diameter < 0.52*pitch || center.diameter > 1.27*pitch {
                    continue;
                }
                let local = 0.30*pitch+0.28;
                // Close a local parallelogram or corroborate a diagonal at
                // its opposite end before inspecting the surrounding patch.
                let near = |offset| self.near(center, add(center.p, offset), local).is_some();
                if !(near(add(a,b)) || near(sub(a,b)) || near(sub(b,a))
                    || (near(mul(a,-1.)) && near(mul(b,-1.)))) { continue; }
                let mut positions = [[None; 7]; 7];
                let mut n = 0;
                let mut forbidden = 0;
                let mut residual = 0.;
                let mut bounds = Bounds::ZERO;
                let pitch_px = pitch*self.step as f64;
                for y in -3i16..=3 {
                    for x in -3i16..=3 {
                        let predicted = add(center.p, add(mul(ax, x as f64), mul(ay, y as f64)));
                        let radius = local + 0.035*pitch*f64::from(x.abs().max(y.abs()));
                        let Some((blob, d)) = self.near(center, predicted, radius) else { continue; };
                        if blob.diameter < 0.44*pitch || blob.diameter > 1.3*pitch { continue; }
                        if (x+y)&1 != 0 { forbidden += 1; continue; }
                        n += 1;
                        positions[(y+3) as usize][(x+3) as usize] = Some(blob.p);
                        residual += d / (pitch*pitch);
                        bounds.include(x,y);
                    }
                }
                if n < 7 || forbidden*5 > n || bounds.width() < 4 || bounds.height() < 4 { continue; }
                let mut repeated = [0; 2];
                for y in 0..6 {
                    for x in 0..7 {
                        if positions[y][x].is_none() { continue; }
                        if x+1 < 7 && positions[y+1][x+1].is_some() { repeated[0] += 1; }
                        if x > 0 && positions[y+1][x-1].is_some() { repeated[1] += 1; }
                    }
                }
                if repeated[0].min(repeated[1]) < 2 { continue; }
                let score = n as f64 - 2.*forbidden as f64 - 8.*residual;
                if score <= best_score { continue; }
                let mut fit = Fit::new(origin, pitch_px);
                for (y,row) in positions.into_iter().enumerate() {
                    for (x,p) in row.into_iter().enumerate() {
                        if let Some(p) = p { fit.add(x as i16-3,y as i16-3,self.source(p),1.); }
                    }
                }
                let Some(map) = fit.solve(false) else { continue; };
                let polarity = if center.bright { -1. } else { 1. };
                let Some(read) = signal(image,map,0.,0.,polarity) else { continue; };
                if read.strength < 11. || read.radial < 7. { continue; }
                best_score = score;
                best = Some(Seed { map, origin, pitch: pitch_px, contrast: read.strength, polarity });
            }
        }
        best
    }
}

fn take_run(tags: &mut [u8], width: usize, y: usize, x: usize, polarity: u8) -> Run {
    let row = y*width;
    let tags = &mut tags[row..row+width];
    let mut left = x;
    let mut right = x+1;
    while left > 0 && tags[left-1] == polarity { left -= 1; }
    while right < width && tags[right] == polarity { right += 1; }
    tags[left..right].fill(2);
    Run { start: (row+left) as u16, width: (right-left) as u8 }
}

/// Otsu split on a local histogram. Ignore nearly constant tiles (including
/// sensor/JPEG noise), without making the majority color a polarity decision.
fn threshold(hist: &[u32; 256], n: usize) -> Option<u8> {
    let total: u32 = hist.iter().enumerate().map(|(v, &count)| v as u32*count).sum();
    let mut seen = 0;
    let mut sum = 0;
    let mut best = 0.;
    let mut threshold = 0;
    let mut separation = 0.;
    let tail = (n as u32/550).max(3);
    for (i, &part) in hist.iter().enumerate() {
        if part == 0 { continue; }
        seen += part;
        sum += part*i as u32;
        let other = n as u32 - seen;
        if seen < tail || other < tail { continue; }
        let a = f64::from(sum)/f64::from(seen);
        let b = f64::from(total-sum)/f64::from(other);
        let score = (b-a).powi(2)*f64::from(seen)*f64::from(other);
        if score > best {
            best = score;
            separation = b-a;
            threshold = ((a+ b)*0.5).floor() as u8;
        }
    }
    (separation >= 15.).then_some(threshold)
}
