// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

//! Original-pixel DotCode lattice nomination, independent of the grid decoder.
//! Candidate coordinates are neutral: the seed site is even and both physical
//! axes have positive winding, but neither axis identifies canonical rows yet.

mod blobs;
mod dot_only;
mod geom;
mod grow;
mod observe;

use crate::{clock::perf_counter, execution::MatrixImage};

use super::{data_words, GridDecoder, Record, MAX_TEXT_BYTES, UNKNOWN};
use blobs::{Tile, CORE};
pub(crate) use dot_only::DotOnly;
use geom::{norm2, sub, Bounds, Map, Point};
use grow::{Body, Growth};

const CAPACITY: usize = 128;
const MAX_SITES: usize = 202*202; // 200 observed centers and one hypothesis at each end.
const QUANTUM: usize = 192;

#[derive(Clone, Copy, Debug)]
pub(crate) struct Candidate {
    pub(crate) corners: [f64; 8],
    pub(crate) fit_error: f64,
    pub(crate) contrast: f64,
    map: Map,
    inverse: Map,
    observed: Bounds,
    polarity: f64,
    allowed: u16,
    preferred: u8,
}

impl Candidate {
    fn new(body: Body, supplied: Option<Map>) -> Option<Self> {
        let mut allowed = 0;
        let mut best = None;
        let mut score = f64::INFINITY;
        for sides in 0u8..16 {
            let b = body.observed.expand(sides);
            if data_words(b.height() as u16, b.width() as u16).is_none() { continue; }
            let Some(corners) = body.map.corners(b) else { continue; };
            let cost = if let Some(supplied) = supplied {
                let Some(cost) = quad_distance(supplied, &corners) else { continue; };
                if cost > 0.33 { continue; }
                cost
            } else {
                let mut cost = sides.count_ones() as f64;
                for (i, &ink) in body.edge.iter().enumerate() {
                    if sides & (1<<i) == 0 { continue; }
                    let length = if i < 2 { b.height() } else { b.width() };
                    cost += f64::from(ink) / length as f64;
                }
                cost
            };
            allowed |= 1<<sides;
            if cost < score { best = Some((sides, corners)); score = cost; }
        }
        let (preferred, corners) = best?;
        Some(Self { corners, fit_error: body.fit_error, contrast: body.contrast, map: body.map,
            inverse: body.map.inverse(), observed: body.observed, polarity: body.polarity, allowed, preferred })
    }

    pub(crate) fn inverted(self) -> bool { self.polarity < 0. }

    fn covers(self, [x,y]: Point) -> bool {
        self.inverse.point(x,y).is_some_and(|[x,y]| {
            let b = self.observed;
            x >= b.x0 as f64 - 0.35 && x <= b.x1 as f64 + 0.35
                && y >= b.y0 as f64 - 0.35 && y <= b.y1 as f64 + 0.35
        })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Progress { Pending, Done, Deadline, WorkLimit }

struct Search {
    tile: Tile,
    growth: Growth,
    active: Option<(Point, f64)>,
    window: [usize; 4],
    core: [usize; 4],
    next: [usize; 2],
    next_seed: usize,
    step: usize,
    restricted: Option<Map>,
    recent: [Option<(Point, f64)>; 8],
    recent_next: usize,
}

impl Search {
    fn new() -> Self {
        Self { tile: Tile::new(), growth: Growth::new(), active: None, window: [0;4], core: [0;4],
            next: [0;2], next_seed: 0, step: 1, restricted: None, recent: [None;8], recent_next: 0 }
    }

    fn reset(&mut self) {
        self.tile.len = 0;
        self.growth.clear();
        self.active = None;
        self.window = [0;4];
        self.core = [0;4];
        self.next_seed = 0;
        self.restricted = None;
        self.recent.fill(None);
        self.recent_next = 0;
    }

    fn start(&mut self, window: [usize; 4], restricted: Option<Map>) {
        self.reset();
        self.window = window;
        self.next = [window[0],window[1]];
        self.restricted = restricted;
        let short = (window[2]-window[0]).min(window[3]-window[1]);
        self.step = if short >= 640 { (short/850 + 1).clamp(2,4) } else { 1 };
    }

    fn done(&self) -> bool {
        self.active.is_none() && self.next_seed >= self.tile.len && self.next[1] >= self.window[3]
    }

    fn tick(&mut self, image: MatrixImage<'_>, deadline: f64,
            already_fitted: impl FnOnce(Point) -> bool) -> Option<Candidate> {
        if let Some(seed) = self.active {
            if self.growth.step(image,self.restricted) { return None; }
            self.active = None;
            self.recent[self.recent_next] = Some(seed);
            self.recent_next = (self.recent_next+1)%self.recent.len();
            return Candidate::new(self.growth.finish(image,deadline)?,self.restricted);
        }
        if self.next_seed >= self.tile.len {
            let [x,y] = self.next;
            let size = CORE*self.step;
            self.core = [x,y,(x+size).min(self.window[2]),(y+size).min(self.window[3])];
            self.next = if self.core[2] == self.window[2] { [self.window[0],self.core[3]] }
                else { [self.core[2],y] };
            self.tile.read(image,self.core,self.step,deadline);
            self.next_seed = 0;
            self.recent.fill(None);
            self.recent_next = 0;
            return None;
        }
        let i = self.next_seed;
        self.next_seed += (self.tile.len/108).max(1);
        let p = self.tile.center(i);
        if p[0] < self.core[0] as f64 || p[0] >= self.core[2] as f64
            || p[1] < self.core[1] as f64 || p[1] >= self.core[3] as f64 || already_fitted(p) {
            return None;
        }
        if let Some(restrict) = self.restricted {
            let [u,v] = restrict.point(p[0],p[1])?;
            if !(-0.10..=1.10).contains(&u) || !(-0.10..=1.10).contains(&v) { return None; }
        }
        if self.recent.iter().flatten().any(|&(origin,pitch)| norm2(sub(origin,p)) < 3.5*pitch*pitch) {
            return None;
        }
        let seed = self.tile.seed(image,i,deadline)?;
        self.growth.start(seed);
        self.active = Some((seed.origin,seed.pitch));
        None
    }
}

pub(crate) struct Frontend {
    search: Search,
    candidates: Vec<Candidate>,
    ready: bool,
    status: Progress,
}

impl Frontend {
    pub(crate) fn new() -> Self {
        Self { search: Search::new(), candidates: Vec::with_capacity(CAPACITY), ready: false,
            status: Progress::Pending }
    }

    pub(crate) fn reset(&mut self) {
        self.search.reset();
        self.candidates.clear();
        self.ready = false;
        self.status = Progress::Pending;
    }

    pub(crate) fn count(&self) -> usize { self.candidates.len() }
    pub(crate) fn candidate(&self, i: usize) -> Candidate { self.candidates[i] }

    pub(crate) fn advance(&mut self, image: MatrixImage<'_>, deadline: f64, admit_until: f64) -> Progress {
        if self.status != Progress::Pending { return self.status; }
        let now = perf_counter();
        if now >= deadline { self.status = Progress::Deadline; return self.status; }
        if now >= admit_until { return self.status; }
        if image.width < 8 || image.height < 8 { self.status = Progress::Done; return self.status; }
        if !self.ready {
            self.search.start([0,0,image.width as usize,image.height as usize],None);
            self.ready = true;
        }
        for _ in 0..QUANTUM {
            let now = perf_counter();
            if now >= deadline { self.status = Progress::Deadline; break; }
            if self.search.done() { self.status = Progress::Done; break; }
            if now >= admit_until { break; }
            if let Some(candidate) = self.search.tick(image,deadline,|p| self.candidates.iter().any(|c| c.covers(p))) {
                if perf_counter() >= deadline { self.status = Progress::Deadline; break; }
                if self.candidates.len() == CAPACITY { self.status = Progress::WorkLimit; break; }
                self.candidates.push(candidate);
                break;
            }
        }
        self.status
    }
}

/// Normalized corner distance measured in a caller's quad coordinates. The
/// canonical first vertex can change with fit noise even for the same quad.
fn quad_distance(restrict: Map, corners: &[f64; 8]) -> Option<f64> {
    let mut points = [[0.;2];4];
    for i in 0..4 { points[i] = restrict.point(corners[2*i],corners[2*i+1])?; }
    let square = [[0.,0.],[1.,0.],[1.,1.],[0.,1.]];
    (0..4).map(|phase| {
        (0..4).map(|i| norm2(sub(points[(i+phase)%4],square[i]))).sum::<f64>()
    }).reduce(f64::min).map(|q| (q*0.25).sqrt())
}

#[derive(Clone, Copy)]
struct Levels { strength: i16, radial: i16, paper: u8 }

impl Levels {
    const MISSING: Self = Self { strength: i16::MIN, radial: 0, paper: 0 };
}

pub(crate) struct Decoder {
    pub(crate) grid: GridDecoder,
    pub(crate) text: String,
    pub(crate) corners: [f64; 8],
    accepted: Record,
    local: Option<Box<Search>>,
    levels: Box<[Levels]>,
    cells: Box<[u8]>,
}

impl Decoder {
    pub(crate) fn new() -> Self {
        Self { grid: GridDecoder::new(), text: String::with_capacity(MAX_TEXT_BYTES), corners: [0.; 8],
            accepted: Record::new(), local: None, levels: vec![Levels::MISSING; MAX_SITES].into_boxed_slice(),
            cells: vec![UNKNOWN; MAX_SITES].into_boxed_slice() }
    }

    fn clear_result(&mut self) {
        self.grid.result.clear();
        self.accepted.clear();
        self.text.clear();
        self.corners.fill(0.);
    }

    pub(crate) fn reset(&mut self) {
        self.clear_result();
        if let Some(local) = &mut self.local { local.reset(); }
    }

    /// Same structural fitter, admitted only inside the supplied quad and a
    /// bounded halo. Pixel discovery cannot escape to an unrelated body.
    pub(crate) fn supplied(&mut self,image: MatrixImage<'_>,corners: &[f64;8],deadline: f64) -> Option<Candidate> {
        self.reset();
        let restrict = Map::quad(corners,deadline)?.inverse();
        let span = |c: usize, limit: i64| {
            let mut lo = f64::INFINITY;
            let mut hi = f64::NEG_INFINITY;
            for i in 0..4 { lo = lo.min(corners[2*i+c]); hi = hi.max(corners[2*i+c]); }
            let m = 0.13*(hi-lo) + 3.;
            [((lo-m).floor() as usize).min(limit as usize), ((hi+m).ceil() as usize).min(limit as usize)]
        };
        let [x0,x1] = span(0,image.width);
        let [y0,y1] = span(1,image.height);
        if x1.saturating_sub(x0).min(y1.saturating_sub(y0)) < 7 { return None; }
        let search = self.local.get_or_insert_with(|| Box::new(Search::new()));
        search.start([x0,y0,x1,y1],Some(restrict));
        let mut best = None;
        let mut score = f64::INFINITY;
        while !search.done() {
            if perf_counter() >= deadline { search.reset(); return None; }
            if let Some(c) = search.tick(image,deadline,|_| false) {
                let Some(geometry) = quad_distance(restrict,&c.corners) else { continue; };
                let cost = geometry + c.fit_error*0.45;
                if cost < score { best = Some(c); score = cost; }
                if geometry < 0.065 && c.fit_error < 0.12 { break; }
            }
        }
        search.reset();
        (perf_counter() < deadline).then_some(best).flatten()
    }

    pub(crate) fn decode(&mut self,image: MatrixImage<'_>,candidate: Candidate,deadline: f64) -> Option<()> {
        self.clear_result();
        let decoded = self.decode_inner(image,candidate,deadline);
        if decoded.is_none() { self.clear_result(); }
        decoded
    }

    fn decode_inner(&mut self,image: MatrixImage<'_>,candidate: Candidate,deadline: f64) -> Option<()> {
        let union = candidate.observed.expand(15);
        self.classify(image,candidate,union,deadline)?;
        let index = |x: i16,y: i16| (y-union.y0) as usize*union.width() + (x-union.x0) as usize;
        let mut accepted_extent = None;
        for variant in std::iter::once(candidate.preferred).chain((0..16).filter(|&v| v != candidate.preferred)) {
            if candidate.allowed & (1<<variant) == 0 { continue; }
            let b = candidate.observed.expand(variant);
            for quarter in 0..4 {
                if perf_counter() >= deadline { return None; }
                let (x0,y0) = orient(b,quarter,0,0);
                if (x0+y0)&1 != 0 { continue; } // Measured phase, not image orientation.
                let (rows,columns) = if quarter&1 == 0 { (b.height(),b.width()) } else { (b.width(),b.height()) };
                // The two phase-compatible turns are fold aliases: a quarter
                // turn maps the odd-row fold's reversed major axis and every
                // reserved corner back to the even-row fold's original site.
                // No raster can distinguish their dimension labels. Report
                // the orientation-independent odd-row representative once.
                if rows & 1 == 0 { continue; }
                let cells = &self.cells;
                if self.grid.decode_extent(rows,columns,|r,c| {
                    let (x,y) = orient(b,quarter,r as i16,c as i16);
                    if (x+y)&1 == 0 { cells[index(x,y)] } else { UNKNOWN }
                },deadline).is_none() { continue; }
                if let Some(previous) = accepted_extent {
                    if previous != b || !self.accepted.same_message(&self.grid.result) { return None; }
                }
                if accepted_extent.is_none() || self.grid.result.corrected_codewords < self.accepted.corrected_codewords {
                    accepted_extent = Some(b);
                    self.accepted.copy_from(&self.grid.result);
                    self.corners = candidate.map.corners(b)?;
                }
            }
        }
        if self.accepted.rows == 0 || perf_counter() >= deadline { return None; }
        self.grid.result.copy_from(&self.accepted);
        self.grid.result.has_text = self.grid.result.payload.write_text(&mut self.text,deadline)?;
        (perf_counter() < deadline).then_some(())
    }

    fn classify(&mut self, image: MatrixImage<'_>, c: Candidate, b: Bounds, deadline: f64) -> Option<()> {
        let w = b.width();
        let h = b.height();
        let paper_offset = if c.polarity > 0. { 0. } else { 255. };
        let phase = ((b.x0+b.y0)&1) as usize;
        for y in 0..h {
            if perf_counter() >= deadline { return None; }
            for x in (((y+phase)&1)..w).step_by(2) {
                self.levels[y*w+x] = observe::signal(image,c.map,(b.x0+x as i16) as f64,
                    (b.y0+y as i16) as f64,c.polarity).map_or(Levels::MISSING,|q| Levels {
                        strength: q.strength.round() as i16, radial: q.radial.round() as i16,
                        paper: (q.paper+paper_offset).round() as u8,
                    });
            }
        }
        // Calibrate against independently measured nearby dots and paper. Keep
        // marginal centers as erasures; a dark scratch covering the annulus
        // does not turn an unobserved center into a confident white site.
        for y in (0..h).step_by(6) {
            if perf_counter() >= deadline { return None; }
            for x in (0..w).step_by(6) {
                let mut strengths = [0.;3];
                let mut papers = [0.;3];
                let left = x.saturating_sub(3);
                for row in y.saturating_sub(3)..(y+9).min(h) {
                    let start = left + ((row+phase+left)&1);
                    for col in (start..(x+9).min(w)).step_by(2) {
                        let q = self.levels[row*w+col];
                        if q.strength == i16::MIN { continue; }
                        remember(&mut papers,f64::from(q.paper));
                        if q.radial > q.strength/4 { remember(&mut strengths,f64::from(q.strength)); }
                    }
                }
                let local = strengths[0].clamp((c.contrast*0.26).max(8.),(c.contrast*1.49).max(8.));
                for row in y..(y+6).min(h) {
                    let start = x + ((row+phase+x)&1);
                    for col in (start..(x+6).min(w)).step_by(2) {
                        let i = row*w+col;
                        let q = self.levels[i];
                        let strength = f64::from(q.strength);
                        self.cells[i] = if q.strength == i16::MIN { UNKNOWN }
                            else if strength >= (0.32*local).max(6.) && f64::from(q.radial) >= (0.14*local).max(3.) { 1 }
                            else if strength <= (0.14*local).max(4.) && papers[0]-f64::from(q.paper) <= (local*0.53).max(15.) { 0 }
                            else { UNKNOWN };
                    }
                }
            }
        }
        Some(())
    }
}

#[inline]
fn remember(top: &mut [f64; 3], value: f64) {
    if value > top[0] {
        top[0] = value.min(top[1]);
        top[1] = value.max(top[1]).min(top[2]);
        top[2] = value.max(top[2]);
    }
}

#[inline]
fn orient(b: Bounds, quarter: usize, row: i16, col: i16) -> (i16,i16) {
    match quarter {
        0 => (b.x0+col,b.y0+row),
        1 => (b.x1-row,b.y0+col),
        2 => (b.x1-col,b.y1-row),
        _ => (b.x0+row,b.y1-col),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Independent matrices use packed eligible sites, most significant first.
    fn raster(printed: &[u16], bits: usize, columns: usize) -> (Vec<u8>, usize, usize, Candidate) {
        const PITCH: usize = 6;
        const PAD: usize = 12;
        let rows = printed.len();
        let width = columns*PITCH + 2*PAD;
        let height = rows*PITCH + 2*PAD;
        let mut pixels = vec![255u8; width*height];
        for row in 0..rows {
            for col in ((row&1)..columns).step_by(2) {
                if printed[row] >> (bits-1-col/2) & 1 == 0 { continue; }
                for dy in 0..PITCH {
                    for dx in 0..PITCH {
                        if (dx as f64-2.5).powi(2) + (dy as f64-2.5).powi(2) <= 2.4f64.powi(2) {
                            pixels[(PAD + row*PITCH + dy)*width + PAD + col*PITCH + dx] = 0;
                        }
                    }
                }
            }
        }
        let observed = Bounds { x0: 0, x1: columns as i16-1, y0: 0, y1: rows as i16-1 };
        let center = PAD as f64 + PITCH as f64*0.5;
        let map = Map::affine([center,center],[PITCH as f64,0.],[0.,PITCH as f64]);
        let candidate = Candidate::new(Body { map, observed, edge: [1;4],
            contrast: 255., polarity: 1., fit_error: 0. },None).unwrap();
        (pixels,width,height,candidate)
    }

    #[test]
    fn opposite_parity_body_has_two_winding_preserving_orientations() {
        for bounds in [Bounds { x0: -3, x1: 5, y0: -2, y1: 7 },
            Bounds { x0: -4, x1: 5, y0: -3, y1: 5 }] {
            let mut canonical = 0;
            for rotation in 0..4 {
                let (x,y) = orient(bounds,rotation,0,0);
                if (x+y)&1 != 0 { continue; }
                canonical += 1;
                let (rows,columns) = if rotation&1 == 0 { (bounds.height(),bounds.width()) }
                    else { (bounds.width(),bounds.height()) };
                for row in 0..rows {
                    for col in 0..columns {
                        let (x,y) = orient(bounds,rotation,row as i16,col as i16);
                        assert!((bounds.x0..=bounds.x1).contains(&x));
                        assert!((bounds.y0..=bounds.y1).contains(&y));
                        assert_eq!(((x+y)&1) as usize,(row+col)&1);
                    }
                }
            }
            assert_eq!(canonical,2);
        }
    }

    #[test]
    fn both_physical_fold_aliases_read_identical_sites_including_reserved() {
        use crate::image::BarryGray;

        // Fig. 7A, mask 3, packed eligible rows from the independently
        // published grid retained in Zint (see NOTICE-DotCode).
        let printed = [0xd4,0x4c,0x90,0xd4,0xbc,0xe4,0xa0,0x98,0x9a,0xfc];
        const ROWS: usize = 10;
        const COLUMNS: usize = 13;
        let (pixels,width,height,candidate) = raster(&printed,8,COLUMNS);
        let printed_at = |row: usize, col: usize| ((printed[row] >> (7-col/2)) & 1) as u8;
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: width as i64,
            height: height as i64, stride: width as i64 };
        let bounds = candidate.observed;
        let union = bounds.expand(15);
        let mut decoder = Decoder::new();
        decoder.classify(image,candidate,union,f64::INFINITY).unwrap();
        let mut traces = [Vec::new(),Vec::new()];
        for (quarter, trace) in traces.iter_mut().enumerate() {
            let (rows,columns) = if quarter == 0 { (ROWS,COLUMNS) } else { (COLUMNS,ROWS) };
            let cells = &decoder.cells;
            decoder.grid.decode(rows,columns,|row,col| {
                let (x,y) = orient(bounds,quarter,row as i16,col as i16);
                let index = (y-union.y0) as usize*union.width() + (x-union.x0) as usize;
                assert_eq!(cells[index],printed_at(y as usize,x as usize));
                trace.push((x,y,cells[index]));
                cells[index]
            },f64::INFINITY).unwrap();
            assert_eq!(decoder.grid.result.payload.bytes(),b"2741");
            assert_eq!(decoder.grid.result.mask,3);
        }
        assert_eq!(traces[0].len(),ROWS*COLUMNS/2);
        assert_eq!(traces[0],traces[1]);
        decoder.decode(image,candidate,f64::INFINITY).unwrap();
        assert_eq!((decoder.grid.result.rows,decoder.grid.result.columns),(13,10));
        assert_eq!(decoder.grid.result.payload.bytes(),b"2741");
        assert_eq!(decoder.corners,candidate.corners);
    }

    #[test]
    fn full_parity_interpolation_cannot_nominate_a_different_extent() {
        use crate::image::BarryGray;

        // Independently printed Fig. 6 mask 3 from the pinned Zint vectors
        // (see NOTICE-DotCode). Two fictitious blank columns give exactly as
        // many malformed words as parity checks. Interpolation is possible
        // for that extent, but it supplies no independent verification.
        let printed = [0x88f,0xdd4,0xa7e,0xf72,0xf47,0x25c,0x2fb,0x18e,
            0x501,0xefe,0x8f5,0xf32,0xf89,0x9a6,0xa69,0xe6a];
        let (pixels,width,height,candidate) = raster(&printed,12,23);
        let image = MatrixImage { pixels: BarryGray::new(&pixels), width: width as i64,
            height: height as i64, stride: width as i64 };
        let mut decoder = Decoder::new();
        decoder.decode(image,candidate,f64::INFINITY).unwrap();
        assert_eq!((decoder.grid.result.rows,decoder.grid.result.columns),(23,16));
        assert_eq!(decoder.grid.result.mask,3);
        assert_eq!(decoder.grid.result.corrected_codewords,0);
        assert_eq!(decoder.grid.result.payload.bytes(),b"1707062010ABC123456");
        assert!(decoder.grid.result.payload.gs1);
        assert_eq!(decoder.corners,candidate.corners);
    }
}
