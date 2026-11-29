// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use crate::execution::MatrixImage;

use super::geom::{Map, Point};

pub(super) struct Signal {
    pub strength: f64,
    pub radial: f64,
    pub paper: f64,
    ring: [f64; 4],
}

const RADIUS: f64 = 0.71;

/// Contrast is signed by the fitted polarity. The four cardinals lie beyond
/// the dot and before an adjacent eligible site. Their median cancels one
/// damaged annulus sample; opposite arms distinguish a dot from an edge.
#[inline]
pub(super) fn signal(image: MatrixImage<'_>, map: Map, x: f64, y: f64, polarity: f64) -> Option<Signal> {
    let center = polarity*map.at(image,x,y)?;
    let ring = [polarity*map.at(image,x-RADIUS,y)?, polarity*map.at(image,x+RADIUS,y)?,
                polarity*map.at(image,x,y-RADIUS)?, polarity*map.at(image,x,y+RADIUS)?];
    let horizontal = ring[0]+ring[1];
    let vertical = ring[2]+ring[3];
    let min = ring[0].min(ring[1]).min(ring[2].min(ring[3]));
    let max = ring[0].max(ring[1]).max(ring[2].max(ring[3]));
    let paper = (horizontal + vertical - min - max)*0.5;
    let radial = horizontal.min(vertical)*0.5 - center;
    Some(Signal { strength: paper-center, radial, paper, ring })
}

pub(super) struct Observation {
    pub xy: Point,
    pub strength: f64,
    pub shift2: f64,
}

/// Estimate the center from opposite contrast crossings in lattice units.
/// Each axis has its own annulus, so a paper gradient does not shift the
/// estimated center toward the dark side of a label.
pub(super) fn dot(image: MatrixImage<'_>, map: Map, x: f64, y: f64,
                  polarity: f64, contrast: f64) -> Option<Observation> {
    let read = signal(image,map,x,y,polarity)?;
    if read.strength < (contrast*0.24).max(7.) || read.radial < (contrast*0.12).max(4.) {
        return None;
    }
    let core = read.paper-read.strength;
    let mut arms = [0.; 4];
    for (i, [u,v]) in [[-1.,0.],[1.,0.],[0.,-1.],[0.,1.]].into_iter().enumerate() {
        let threshold = (read.ring[i] + core)*0.5;
        if read.ring[i]-core < (contrast*0.12).max(4.) { return None; }
        let mut previous = core;
        let mut before = 0.;
        for next in [0.35, 0.53, RADIUS] {
            let value = if next == RADIUS { read.ring[i] }
                else { polarity*map.at(image,x+next*u,y+next*v)? };
            if value >= threshold {
                arms[i] = before + (next-before)*(threshold-previous)/(value-previous);
                break;
            }
            before = next;
            previous = value;
        }
    }
    let width = arms[0]+arms[1];
    let height = arms[2]+arms[3];
    if width.min(height) < 0.33 || width.max(height) > 1.2 || width.max(height) > 2.15*width.min(height) {
        return None;
    }
    let dx = (arms[1]-arms[0])*0.5;
    let dy = (arms[3]-arms[2])*0.5;
    let shift2 = dx*dx+dy*dy;
    if shift2 > 0.14 { return None; }
    Some(Observation { xy: map.point(x+dx,y+dy)?, strength: read.strength, shift2 })
}
