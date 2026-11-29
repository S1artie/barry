// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::{clock::perf_counter, execution::MatrixImage};

use super::{blobs::Seed, geom::{cross, norm2, sub, Bounds, Fit, Map, Point}, observe::{dot, signal}};

const MAX_SIDE: i16 = 200;
const MARGIN: i16 = 3;
const RADIUS: i16 = MAX_SIDE+MARGIN;
const AXIS: usize = (2*RADIUS+1) as usize;
const LIMIT: usize = (MAX_SIDE as usize).pow(2)/2 + 2*MAX_SIDE as usize;

struct Spot { x: i16, y: i16, xy: Point, strength: f64 }

#[derive(Clone, Copy)]
pub(super) struct Body {
    pub map: Map,
    pub observed: Bounds,
    pub edge: [u16; 4],
    pub contrast: f64,
    pub polarity: f64,
    pub fit_error: f64,
}

pub(super) struct Growth {
    map: Map,
    seed: Seed,
    fit: Fit,
    points: Vec<Spot>,
    bounds: Bounds,
    ring: i16,
}

impl Growth {
    pub(super) fn new() -> Self {
        let p = [0.,0.];
        let map = Map::affine(p,[1.,0.],[0.,1.]);
        let seed = Seed { map, origin: p, pitch: 1., contrast: 0., polarity: 1. };
        Self { map, seed, fit: Fit::new(p,1.), points: Vec::new(), bounds: Bounds::ZERO, ring: 0 }
    }

    pub(super) fn start(&mut self, seed: Seed) {
        self.seed = seed;
        self.map = seed.map;
        self.fit = Fit::new(seed.origin, seed.pitch);
        self.points.clear();
        self.bounds = Bounds::ZERO;
        self.ring = 0;
    }

    pub(super) fn clear(&mut self) { self.points.clear(); }

    // Refit between rings rather than extrapolating an affine tile solution
    // to a large perspective symbol. Each ring is a source-admission quantum.
    pub(super) fn step(&mut self, image: MatrixImage<'_>, restrict: Option<Map>) -> bool {
        let r = self.ring;
        let b = self.bounds;
        let range = |a: i16, b: i16| (a-MARGIN).max(-r)..=(b+MARGIN).min(r);
        if r == 0 {
            self.observe(image, restrict, 0, 0);
        } else {
            let xs = range(b.x0,b.x1);
            let ys = range(b.y0,b.y1);
            for y in [ -r, r ] {
                if ys.contains(&y) { for x in xs.clone() { self.observe(image, restrict, x, y); } }
            }
            for x in [ -r, r ] {
                if xs.contains(&x) {
                    for y in ys.clone() {
                        if y.abs() != r { self.observe(image, restrict, x, y); }
                    }
                }
            }
        }
        if r >= 3 && self.points.len() >= 10 && self.bounds.width().min(self.bounds.height()) >= 4 {
            let projective = self.points.len() >= 16 && self.bounds.width().min(self.bounds.height()) >= 6;
            if let Some(map) = self.fit.solve(projective) {
                if stable(self.map,map,self.bounds,self.seed.pitch,0.72) { self.map = map; }
            }
        }
        self.ring += 1;
        let b = self.bounds;
        let supported = b.x0.abs().max(b.x1).max(b.y0.abs()).max(b.y1);
        self.ring <= RADIUS && self.ring <= supported+MARGIN
            && b.width() <= MAX_SIDE as usize+1 && b.height() <= MAX_SIDE as usize+1
            && self.points.len() < LIMIT && (self.ring <= 4 || self.points.len() >= 6)
    }

    fn observe(&mut self, image: MatrixImage<'_>, restrict: Option<Map>, x: i16, y: i16) {
        if (x+y)&1 != 0 || self.points.len() == LIMIT { return; }
        let u = x as f64;
        let v = y as f64;
        if let Some(restrict) = restrict {
            let Some([a,b]) = self.map.point(u,v).and_then(|[a,b]| restrict.point(a,b)) else { return; };
            if !(-0.15..=1.15).contains(&a) || !(-0.15..=1.15).contains(&b) { return; }
        }
        let Some(o) = dot(image,self.map,u,v,self.seed.polarity,self.seed.contrast) else { return; };
        self.fit.add(x,y,o.xy,1./(1. + 10.*o.shift2));
        self.points.push(Spot { x,y,xy: o.xy,strength: o.strength });
        self.bounds.include(x,y);
    }

    pub(super) fn finish(&mut self, image: MatrixImage<'_>, deadline: f64) -> Option<Body> {
        let bounds = self.bounds;
        if self.points.len() < 13 || bounds.width().min(bounds.height()) < 4
            || bounds.width().max(bounds.height()) > MAX_SIDE as usize || self.ring > RADIUS {
            return None;
        }
        let mut rows = [0u16; AXIS];
        let mut cols = [0u16; AXIS];
        let mut residual = 0.;
        let mut strength = 0.;
        let mut fit = Fit::new(self.seed.origin,self.seed.pitch);
        let idx = |v: i16| (v+RADIUS) as usize;
        let mut n = 0;
        let mut quarters = [0; 4];
        let x_mid = (bounds.x0+bounds.x1).div_euclid(2);
        let y_mid = (bounds.y0+bounds.y1).div_euclid(2);
        for (i, spot) in self.points.iter().enumerate() {
            if i%128 == 0 && perf_counter() >= deadline { return None; }
            let p = self.map.point(spot.x as f64,spot.y as f64)?;
            let r = norm2(sub(p,spot.xy))/(self.seed.pitch*self.seed.pitch);
            if r > 0.14 { continue; }
            fit.add(spot.x,spot.y,spot.xy,1./(1. + 16.*r));
            residual += r;
            strength += spot.strength;
            rows[idx(spot.y)] += 1;
            cols[idx(spot.x)] += 1;
            quarters[usize::from(spot.x > x_mid) + 2*usize::from(spot.y > y_mid)] += 1;
            n += 1;
        }
        let mut observed = bounds;
        while cols[idx(observed.x0)] == 0 { observed.x0 += 1; if observed.x0 > observed.x1 { return None; } }
        while cols[idx(observed.x1)] == 0 { observed.x1 -= 1; }
        while rows[idx(observed.y0)] == 0 { observed.y0 += 1; }
        while rows[idx(observed.y1)] == 0 { observed.y1 -= 1; }
        let w = observed.width();
        let h = observed.height();
        let area = w*h;
        if n*5 < 4*self.points.len() || n < 13 || n*100 < 14*area || n*100 > 40*area
            || w.min(h) < 4 || quarters.into_iter().min()? < (area/128).max(2) {
            return None;
        }
        if cols[idx(observed.x0)..=idx(observed.x1)].windows(3).any(|w| w == [0,0,0])
            || rows[idx(observed.y0)..=idx(observed.y1)].windows(3).any(|w| w == [0,0,0]) {
            return None;
        }
        let error = (residual / n as f64).sqrt();
        if error > 0.20 { return None; }
        let map = fit.solve(n >= 16 && w.min(h) >= 5).filter(|&new| {
            stable(self.map,new,observed,self.seed.pitch,0.38)
        }).unwrap_or(self.map);
        let contrast = strength/n as f64;
        let clean = self.validate(image,map,observed,contrast,deadline)?;
        let edge = [cols[idx(observed.x0)], cols[idx(observed.x1)],
                    rows[idx(observed.y0)], rows[idx(observed.y1)]];
        Some(Body { map, observed, edge, contrast, polarity: self.seed.polarity,
            fit_error: error + clean })
    }

    fn validate(&self, image: MatrixImage<'_>, map: Map, bounds: Bounds,
                contrast: f64, deadline: f64) -> Option<f64> {
        let mut seen = 0;
        let mut forbidden = 0;
        let step = ((bounds.width()*bounds.height()/180) as f64).sqrt() as usize | 1;
        for y in (bounds.y0..=bounds.y1).step_by(step) {
            if perf_counter() >= deadline { return None; }
            for x in (bounds.x0..=bounds.x1).step_by(step) {
                if (x+y)&1 == 0 { continue; }
                if let Some(q) = signal(image,map,x as f64,y as f64,self.seed.polarity) {
                    seen += 1;
                    if q.strength > (0.40*contrast).max(10.) && q.radial > (0.26*contrast).max(7.) {
                        forbidden += 1;
                    }
                }
            }
        }
        if seen == 0 || forbidden > (seen/18).max(1) { return None; }
        // The expansion could otherwise stop on a crowded, partial patch.
        // Verify that the immediately following bands do not continue with
        // a substantial population of compact dots of the same phase.
        let mut hits = 0;
        let mut guard = 0;
        for x in [bounds.x0-1,bounds.x1+1] {
            for y in (bounds.y0..=bounds.y1).step_by(step) {
                if (x+y)&1 != 0 { continue; }
                hits += usize::from(dot(image,map,x as f64,y as f64,self.seed.polarity,contrast).is_some());
                guard += 1;
            }
        }
        for y in [bounds.y0-1,bounds.y1+1] {
            for x in (bounds.x0..=bounds.x1).step_by(step) {
                if (x+y)&1 != 0 { continue; }
                hits += usize::from(dot(image,map,x as f64,y as f64,self.seed.polarity,contrast).is_some());
                guard += 1;
            }
        }
        if hits > (guard/14).max(1) || perf_counter() >= deadline { return None; }
        Some(forbidden as f64/seen as f64 + hits as f64/guard.max(1) as f64)
    }
}

fn stable(previous: Map, map: Map, bounds: Bounds, pitch: f64, max_shift: f64) -> bool {
    bounds.edges().into_iter().chain([[0.,0.]]).all(|[x,y]| {
        let Some((p, q, u, v)) = previous.point(x,y).zip(map.point(x,y))
            .zip(map.point(x+1.,y).zip(map.point(x,y+1.))).map(|((p,q),(u,v))| (p,q,u,v))
            else { return false; };
        let u = sub(u,q);
        let v = sub(v,q);
        let scale = pitch*pitch;
        norm2(sub(p,q)) <= max_shift*max_shift*scale && cross(u,v) > 0.18*scale
            && norm2(u).max(norm2(v)) < 4.*scale
    })
}
