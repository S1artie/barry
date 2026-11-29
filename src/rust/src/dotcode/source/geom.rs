// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::{execution::MatrixImage, projective::quad_homography, qr::numerics::barry_core__qr_sample_point};

pub(super) type Point = [f64; 2];

#[inline]
pub(super) fn add(a: Point, b: Point) -> Point { [a[0] + b[0], a[1] + b[1]] }
#[inline]
pub(super) fn sub(a: Point, b: Point) -> Point { [a[0] - b[0], a[1] - b[1]] }
#[inline]
pub(super) fn mul(a: Point, v: f64) -> Point { [a[0] * v, a[1] * v] }
#[inline]
pub(super) fn norm2(a: Point) -> f64 { a[0] * a[0] + a[1] * a[1] }
#[inline]
pub(super) fn cross(a: Point, b: Point) -> f64 { a[0] * b[1] - a[1] * b[0] }

#[derive(Clone, Copy, Debug)]
pub(super) struct Map([f64; 9]);

impl Map {
    pub(super) fn affine(origin: Point, x: Point, y: Point) -> Self {
        Self([x[0], y[0], origin[0], x[1], y[1], origin[1], 0., 0., 1.])
    }

    pub(super) fn quad(corners: &[f64; 8], deadline: f64) -> Option<Self> {
        let mut map = Self([0.; 9]);
        quad_homography(corners, 1., 1., &mut map.0, deadline).then_some(map)
    }

    #[inline]
    pub(super) fn point(self, x: f64, y: f64) -> Option<Point> {
        let [a,b,c,d,e,f,g,h,i] = self.0;
        let den = g*x + h*y + i;
        if den <= 1e-8 || !den.is_finite() { return None; }
        let scale = den.recip();
        Some([(a*x + b*y + c)*scale, (d*x + e*y + f)*scale])
    }

    #[inline]
    pub(super) fn at(self, image: MatrixImage<'_>, x: f64, y: f64) -> Option<f64> {
        sample(image, self.point(x, y)?)
    }

    pub(super) fn inverse(self) -> Self {
        let [a,b,c,d,e,f,g,h,i] = self.0;
        let mut v = [e*i-f*h, c*h-b*i, b*f-c*e, f*g-d*i, a*i-c*g, c*d-a*f,
                     d*h-e*g, b*g-a*h, a*e-b*d];
        if a*v[0] + b*v[3] + c*v[6] < 0. { v.iter_mut().for_each(|c| *c = -*c); }
        Self(v)
    }

    pub(super) fn corners(self, bounds: Bounds) -> Option<[f64; 8]> {
        let points = bounds.edges().map(|[x, y]| self.point(x, y));
        let [a,b,c,d] = points;
        let points = [a?, b?, c?, d?];
        if (0..4).any(|i| {
            let a = points[i];
            let b = points[(i + 1) & 3];
            let c = points[(i + 2) & 3];
            !(cross(sub(b, a), sub(c, b)) > 1e-6)
        }) { return None; }
        let first = (0..4).min_by(|&a, &b| points[a][1].total_cmp(&points[b][1])
            .then(points[a][0].total_cmp(&points[b][0])))?;
        Some(std::array::from_fn(|i| points[(first + i / 2) & 3][i & 1]))
    }
}

#[inline]
pub(super) fn sample(image: MatrixImage<'_>, [x,y]: Point) -> Option<f64> {
    let mut value = [0.];
    let mut valid = [0];
    barry_core__qr_sample_point(image.pixels, image.width, image.height, image.stride,
        x, y, &mut value, &mut valid, 0);
    (valid[0] != 0).then_some(value[0])
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Bounds { pub x0: i16, pub x1: i16, pub y0: i16, pub y1: i16 }

impl Bounds {
    pub(super) const ZERO: Self = Self { x0: 0, x1: 0, y0: 0, y1: 0 };
    pub(super) fn include(&mut self, x: i16, y: i16) {
        self.x0 = self.x0.min(x); self.x1 = self.x1.max(x);
        self.y0 = self.y0.min(y); self.y1 = self.y1.max(y);
    }
    pub(super) fn width(self) -> usize { (self.x1 - self.x0 + 1) as usize }
    pub(super) fn height(self) -> usize { (self.y1 - self.y0 + 1) as usize }
    pub(super) fn expand(self, sides: u8) -> Self {
        Self { x0: self.x0 - i16::from(sides & 1 != 0), x1: self.x1 + i16::from(sides & 2 != 0),
            y0: self.y0 - i16::from(sides & 4 != 0), y1: self.y1 + i16::from(sides & 8 != 0) }
    }
    pub(super) fn edges(self) -> [Point; 4] {
        let [x0,x1,y0,y1] = [self.x0 as f64 - 0.5, self.x1 as f64 + 0.5,
            self.y0 as f64 - 0.5, self.y1 as f64 + 0.5];
        [[x0,y0], [x1,y0], [x1,y1], [x0,y1]]
    }
}

/// Incremental least squares in seed-relative coordinates. Normalizing both
/// spaces avoids fitting a poorly scaled system at a large absolute image origin.
pub(super) struct Fit {
    normal: [[f64; 9]; 8],
    origin: Point,
    pixel_scale: f64,
}

impl Fit {
    const SCALE: f64 = 16.;
    pub(super) fn new(origin: Point, pitch: f64) -> Self {
        Self { normal: [[0.; 9]; 8], origin, pixel_scale: pitch * Self::SCALE }
    }

    pub(super) fn add(&mut self, x: i16, y: i16, q: Point, weight: f64) {
        let x = x as f64 / Self::SCALE;
        let y = y as f64 / Self::SCALE;
        let [u,v] = mul(sub(q, self.origin), self.pixel_scale.recip());
        for (i, row) in [[x,y,1.,0.,0.,0.,-x*u,-y*u,u],
                         [0.,0.,0.,x,y,1.,-x*v,-y*v,v]].iter().enumerate() {
            let first = 3 * i;
            for r in [first, first+1, first+2, 6, 7] {
                let p = row[r] * weight;
                for c in r..9 { self.normal[r][c] += p * row[c]; }
            }
        }
    }

    pub(super) fn solve(&self, projective: bool) -> Option<Map> {
        let mut m = self.normal;
        let n = if projective { 8 } else { 6 };
        for i in 0..n { for j in 0..i { m[i][j] = m[j][i]; } }
        for i in 0..n {
            let pivot = (i..n).max_by(|&a,&b| m[a][i].abs().total_cmp(&m[b][i].abs()))?;
            m.swap(i, pivot);
            if m[i][i].abs() < 1e-10 { return None; }
            let q = m[i][i].recip();
            for c in i+1..n { m[i][c] *= q; }
            m[i][8] *= q;
            for r in 0..n {
                if r == i { continue; }
                let weight = m[r][i];
                for c in i+1..n { m[r][c] -= weight*m[i][c]; }
                m[r][8] -= weight*m[i][8];
            }
        }
        let [a,b,c,d,e,f,mut g,mut h] = m.map(|row| row[8]);
        if !projective { g = 0.; h = 0.; }
        g /= Self::SCALE;
        h /= Self::SCALE;
        let s = self.pixel_scale / Self::SCALE;
        let [x,y] = self.origin;
        let map = Map([a*s + x*g,b*s + x*h,c*self.pixel_scale + x,
            d*s + y*g,e*s + y*h,f*self.pixel_scale + y,g,h,1.]);
        map.0.iter().all(|v| v.is_finite()).then_some(map)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn seed_relative_fit_recovers_projective_axes_at_large_pixel_offsets() {
        let expected = Map([21.1,-3.4,3179.3, 9.2,11.7,2191.7, 0.002,-0.003,1.]);
        let mut fit = Fit::new(expected.point(0.,0.).unwrap(),14.);
        for y in -4i16..=8 {
            for x in -5i16..=7 {
                if (x+y)&1 == 0 {
                    fit.add(x,y,expected.point(x as f64,y as f64).unwrap(),1.);
                }
            }
        }
        let actual = fit.solve(true).unwrap();
        for [x,y] in [[-8.,-5.],[25.,18.],[0.,0.]] {
            let p = expected.point(x,y).unwrap();
            assert!(norm2(sub(actual.point(x,y).unwrap(),p)) < 1e-14);
            assert!(norm2(sub(actual.inverse().point(p[0],p[1]).unwrap(),[x,y])) < 1e-14);
        }
    }
}
