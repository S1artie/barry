// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//
// Records below are observations, not embedded expected answers. Length-prefixed
// scalar arrays preserve signed zero and NaN payload bits for external comparison.
// PROOF_BORROW_PIXELS is substituted by the snapshot builder to borrow each local
// raw buffer using the target's pixel representation; no camera input is needed.
// Compiled only in fresh build-specific proof snapshots, never the shipping crate.
use crate::algorithm::*;
use std::io::{Read, Write};

/// Write a u64 element count followed by exact little-endian binary32 words.
fn f32s(out: &mut impl Write, values: &[f32]) {
    out.write_all(&(values.len() as u64).to_le_bytes()).unwrap();
    for value in values { out.write_all(&value.to_bits().to_le_bytes()).unwrap(); }
}
/// Write binary64 states without decimal conversion or tolerance-based reduction.
fn f64s(out: &mut impl Write, values: &[f64]) {
    out.write_all(&(values.len() as u64).to_le_bytes()).unwrap();
    for value in values { out.write_all(&value.to_bits().to_le_bytes()).unwrap(); }
}
/// Write signed state/sentinel arrays with the same u64 count framing.
fn ints(out: &mut impl Write, values: &[i64]) {
    out.write_all(&(values.len() as u64).to_le_bytes()).unwrap();
    for value in values { out.write_all(&value.to_le_bytes()).unwrap(); }
}
/// Encode completion as a one-element integer record, not a floating-point flag.
fn flag(out: &mut impl Write, value: bool) { ints(out, &[value as i64]); }

/// Consume u32-length-framed descriptors and arenas, emitting completion and every
/// arena word (including guards). Truncation, malformed size and unknown modes
/// fail the harness rather than producing a partial successful observation.
fn kernels(input: &std::path::Path, out: &mut impl Write) {
    let mut input = std::io::BufReader::new(std::fs::File::open(input).unwrap());
    loop {
        let mut size = [0; 4];
        if input.read(&mut size[..1]).unwrap() == 0 { break; }
        input.read_exact(&mut size[1..]).unwrap();
        let length = u32::from_le_bytes(size) as usize;
        let mut bytes = vec![0; length];
        input.read_exact(&mut bytes).unwrap();
        // Descriptor order matches cnn_numerical_vectors.FIELDS; indices remain
        // signed because unused/overlapping input regions are intentional cases.
        let mut p = [0_i64; 16];
        for i in 0..16 { p[i] = i32::from_le_bytes(bytes[i*4..i*4+4].try_into().unwrap()) as i64; }
        assert_eq!(length, 64 + p[15] as usize * 4);
        let mut arena: Vec<f32> = bytes[64..].chunks_exact(4)
            .map(|word| f32::from_le_bytes(word.try_into().unwrap())).collect();
        // Zero and infinity test boundary cancellation without wall-clock races.
        let deadline = if p[14] != 0 { 0.0 } else { f64::INFINITY };
        let finished = match p[0] {
            0 => cnn_stem_span(&mut arena,p[1],p[2],p[4],p[8],deadline,p[11],p[12]),
            1 => cnn_depthwise_span(&mut arena,p[1],p[2],p[4],p[5],p[6],p[7],p[8],p[10]!=0,deadline,p[11],p[12]),
            2 => cnn_pointwise_span(&mut arena,p[1],p[2],p[3],p[4],p[5],p[8],p[9],deadline,p[11],p[12]),
            3 => { cnn_pointwise_eight(&mut arena,p[1],p[2],p[3],p[13],p[8],p[9]); true },
            4 => { cnn_pointwise_four(&mut arena,p[1],p[2],p[3],p[13],p[8],p[9]); true },
            5 => cnn_groupnorm_relu_span(&mut arena,p[1],p[4],p[5],p[8],p[9],deadline,p[11],p[12]),
            // Single-group calls retain the scalar span path for native A/B runs.
            6 => {
                let mut finished = cnn_groupnorm_relu_span(&mut arena,p[1],p[4],p[5],p[8],p[9],deadline,p[11],p[11]);
                for group in p[11]..p[12] {
                    if !finished { break; }
                    finished = cnn_groupnorm_relu_span(&mut arena,p[1],p[4],p[5],p[8],p[9],deadline,group,group+1);
                }
                finished
            },
            7 => { cnn_accumulate_row(&mut arena,p[1],p[2],p[5],p[13],p[6],p[7],f32::from_bits(p[9] as u32)); true },
            // Explicit multiply then add is the independent row recurrence;
            // source reads observe earlier writes when source and target overlap.
            8 => {
                for column in 0..p[13] {
                    let sx = column * p[6] + p[7];
                    if sx >= 0 && sx < p[5] {
                        let product = arena[(p[1]+sx) as usize] * f32::from_bits(p[9] as u32);
                        let index = (p[2]+column) as usize;
                        arena[index] = arena[index] + product;
                    }
                }
                true
            },
            _ => panic!("unknown kernel mode"),
        };
        out.write_all(&(finished as u32).to_le_bytes()).unwrap();
        for value in arena { out.write_all(&value.to_bits().to_le_bytes()).unwrap(); }
    }
}

/// Reuse one decode lane across guard/correlation/sampling calls so stale scratch
/// and first-winner behavior remain observable. Serialize full scratch tails as
/// well as returned counts; sentinels distinguish untouched from computed values.
fn states(out: &mut impl Write) {
    let mut lane = DecodeNumericalLane::new();
    // Dyadic profiles plus exact table-generated guards exercise actual winners,
    // detrended observations, amplitudes, rejection and first-winner ties.
    let mut profile: Vec<f64> = (0..257).map(|i| ((i*37 + i/11*13)%257) as f64).collect();
    for kind in 0..3 {
        for model in 0..12 {
            let size = if kind == 1 { 10 } else { 14 };
            for j in 0..size {
                let t = match kind {
                    1 => asset_get_GRAY_GUARD_1_TABLE(model*size+j),
                    2 => asset_get_GRAY_GUARD_2_TABLE(model*size+j),
                    _ => asset_get_GRAY_GUARD_0_TABLE(model*size+j),
                };
                profile[32+j as usize] = 127.5 - t * 96.0;
            }
            for (position, width, low, high) in [(32.0, 7.0, 0.0, 255.0),
                (0.0, 3.0, 5.0, 90.0), (256.0, 3.0, 5.0, 90.0),
                (64.25, 9.5, 0.0, 255.0), (64.25, 9.5, 1000.0, 1001.0)] {
                lane._guard(&profile,257,low,high,kind,position,width);
                f64s(out,&lane.guard_observed);
                f64s(out,&[lane.guard_error,lane.guard_amplitude]);
            }
        }
    }
    // Table entries are inputs to the scoring kernels, not precomputed answers.
    // Explicit product/add order keeps energy accumulation a binary32 recurrence.
    let mut observed = vec![0.0_f32; 6*28];
    let mut energies = vec![0.0_f32; 6];
    for model in 0..12 {
        for side in 0..2 {
            for pattern in 0..20 {
                for phase in 0..5 {
                    for observation in 0..6 {
                        let mut energy = 0.0_f32;
                        for j in 0..28 {
                            let offset = (((model*40+side*20+pattern)*5+phase)*28)+j;
                            let value = asset_get_GRAY_DIGITS(offset);
                            observed[(observation*28+j) as usize] = value;
                            let product = value * value;
                            energy = energy + product;
                        }
                        energies[observation as usize] = energy;
                    }
                    let first = model*1560;
                    let mut scores = vec![-17.0_f32; 120];
                    lane.correlation_span(&observed,&energies,6,side,false,0,6,first,first+120,
                        side*18720+first,0.0,255.0,&mut scores);
                    f32s(out,&scores);
                    let mut screen = vec![-19.0_f32; 6];
                    lane.correlation_span(&observed,&energies,6,side,true,0,6,0,6,0,0.0,255.0,&mut screen);
                    f32s(out,&screen);
                }
            }
        }
    }
    // Degenerate energies and signed zero retain the original min/max policies.
    for energy in [0.0_f32,-0.0,1.0e-12,1.0] {
        observed.fill(-0.0);
        energies.fill(energy);
        let mut scores = [-17.0_f32; 120];
        lane.correlation_span(&observed,&energies,6,0,false,0,6,0,120,0,0.0,255.0,&mut scores);
        f32s(out,&scores);
    }
    // The logical 7x7 image has an eleven-byte row stride; edge coordinates probe
    // clamping/invalidity without letting row padding masquerade as image pixels.
    let raw: Vec<u8> = (0..77).map(|i| ((i*37+i/3*11)%256) as u8).collect();
    let pixels = PROOF_BORROW_PIXELS;
    for y in [-1.0,-0.0,0.25,3.5,6.0,7.0] {
        for x in [-1.0,-0.0,0.5,4.75,6.0,7.0] {
            f64s(out,&[lane.pixel(pixels,7,7,11,x,y)]);
        }
    }
    let mut values = [-99.0; 28];
    let mut valid = [-9; 28];
    lane.sample_span(pixels,7,7,11,&[-0.5,0.0,0.0,6.0,0.25,3.5,6.0,6.0],
        &[1.0,0.0,1.0,0.0,0.75,-0.25,-1.0,-1.0],7,0,28,0,&mut values,&mut valid);
    f64s(out,&values); ints(out,&valid);
    // Exercise direct and fitted homographies, including singular quadrilaterals;
    // retain solver scratch to expose elimination order, not merely projected xy.
    let qr = QRNumerics::new();
    for corners in [[0.0,0.0,64.0,0.0,64.0,64.0,0.0,64.0],
        [3.25,7.5,62.0,-2.25,53.75,71.5,-4.5,61.0],
        [0.0;8]] {
        let mut homography = [-99.0;9];
        flag(out,quad_homography(&corners,21.0,21.0,&mut homography,f64::INFINITY));
        f64s(out,&homography);
        let mut points = vec![0.0;2048];
        for i in 0..1024 { points[2*i]=(i%32) as f64*0.75; points[2*i+1]=(i/32) as f64*0.75; }
        flag(out,barry_core__qr_project_span(&homography,0,&mut points,0,1024,f64::INFINITY));
        f64s(out,&points);
        let mut normal = [0.0;72]; let mut equation = [0.0;9]; let mut fitted = [-99.0;9];
        let controls = [0.0,0.0,corners[0],corners[1],21.0,0.0,corners[2],corners[3],
            21.0,21.0,corners[4],corners[5],0.0,21.0,corners[6],corners[7]];
        flag(out,qr.solve_projective(&controls,4,21,&mut normal,&mut equation,&mut fitted));
        f64s(out,&normal); f64s(out,&equation); f64s(out,&fitted);
    }
    // All maintained Data Matrix layouts share the same reusable border scratch.
    // Missing samples and flat contrast exercise rejection and untouched tails.
    let mut dm = DmNumerics::new();
    for layout in 0..30 {
        let rows=dm_layout(layout,0); let columns=dm_layout(layout,1);
        let mut points=vec![-99.0;3456]; let mut expected=vec![-9;1728];
        let count=dm.border_points(rows,columns,&mut points,&mut expected,f64::INFINITY);
        ints(out,&[count]); f64s(out,&points); ints(out,&expected);
        let mut samples=vec![0.0;1728]; let mut valid=vec![1;1728];
        for i in 0..count as usize { samples[i]=if expected[i]!=0 { 24.0 } else { 224.0 }; }
        for mode in 0..3 {
            if mode==1 { for i in (0..count as usize).step_by(7) { valid[i]=0; } }
            if mode==2 { samples.fill(127.5); }
            let mut metrics=[-99.0;4];
            flag(out,dm.border_metrics(&samples,&valid,&expected,count,&mut metrics,f64::INFINITY,rows,columns));
            f64s(out,&metrics);
        }
    }
    let frame: Vec<f64>=(0..640).map(|i| ((i*37+i/11*13)%256) as f64).collect();
    let mut levels=[-99.0;2]; flag(out,dm.extrema(&frame,640,&mut levels,f64::INFINITY)); f64s(out,&levels);
    let mut histogram=[-9;256]; let mut thresholds=[-99.0;3];
    ints(out,&[dm.source_thresholds(&frame,640,127.5,&mut histogram,&mut thresholds,f64::INFINITY)]);
    ints(out,&histogram); f64s(out,&thresholds);
    for polarity in 0..2 {
        let mut ends=vec![-9;642];
        ints(out,&[dm.row_runs(&frame,0,640,127.5,&mut ends,f64::INFINITY,polarity)]); ints(out,&ends);
    }
    qr_projection_and_finder_states(out);
}

/// Cover projected-set ownership, denominator edges and finder scratch reuse.
/// Homography stride zero shares one matrix; stride nine supplies one per set.
/// Nonfinite payloads and seven trailing guards expose invalid-point writes.
fn qr_projection_and_finder_states(out: &mut impl Write) {
    let mut qr = QRNumerics::new();
    let raw: Vec<u8> = (0..1079).map(|i| ((i * 37 + i / 11 * 13) % 256) as u8).collect();
    let pixels = PROOF_BORROW_PIXELS;
    let nan = f64::from_bits(0xfff8_fedc_ba98_7654);
    let coefficients = [
        [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        [0.875, -0.125, 2.25, 0.25, 1.125, -1.5, 0.001, -0.002, 1.0],
        [1.0, -0.0, 0.0, -0.0, 1.0, 0.0, -1.0 + 1e-10, 0.0, 1.0],
        [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, -1.0 + 0.5e-10, 0.0, 1.0],
        [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, -1.0 - 1e-10, 0.0, 1.0],
        [nan, -0.0, 0.0, -0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, f64::INFINITY, 0.0, 1.0],
        [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, nan, 1.0],
    ];
    let edges = [-1.0, -0.0, 0.0, 0.5, 1.0, 28.5, 29.0, 30.5, 31.0,
        f64::NEG_INFINITY, f64::INFINITY, nan];
    for stride in [0_i64, 9] {
        for offsets in [vec![0, 0], vec![0, 1, 1, 7, 7, 19], vec![0, 127, 128, 129],
            (0..=30).map(|i| i * 19).collect(), (0..=30).map(|i| i * 17376 / 30).collect()] {
            let sets = offsets.len() - 1;
            let count = *offsets.last().unwrap() as usize;
            for coefficient in coefficients {
                let mut homographies = vec![0.0; if stride == 0 { 9 } else { 9 * sets }];
                for h in homographies.chunks_exact_mut(9) { h.copy_from_slice(&coefficient); }
                let mut points = vec![nan; 2 * (count + 7)];
                for i in 0..count {
                    points[2 * i] = edges[i % edges.len()];
                    points[2 * i + 1] = edges[(i / edges.len() + 3) % edges.len()];
                }
                let mut values = vec![nan; count + 7];
                let mut valid = vec![-9; count + 7];
                // Deliberately reuse mutated buffers for expired then live calls;
                // the emitted stream captures the actual transition, not a reset.
                for deadline in [0.0, f64::INFINITY] {
                    flag(out, qr.sample_projected_sets(pixels, 29, 31, 35, &homographies, stride,
                        &offsets, sets as i64, &mut points, &mut values, &mut valid, deadline));
                    f64s(out, &points); f64s(out, &values); ints(out, &valid);
                }
            }
        }
    }
    // Counts straddle internal block boundaries. Finder capacity and offset leave
    // observable unused storage; nonfinite inputs test rejection, not sanitizing.
    for count in [0_usize, 1, 4, 5, 63, 64, 65, 127, 128, 129, 2048] {
        for nonfinite in [false, true] {
            let mut values = vec![0.0; count];
            for (i, value) in values.iter_mut().enumerate() {
                *value = if nonfinite && i % 17 == 0 { nan }
                    else if matches!(i % 14, 0 | 2 | 3 | 4 | 6) { 0.0 } else { 255.0 };
            }
            let mut thresholds = vec![-99.0; count + 7];
            let mut ends = vec![-9; count + 7];
            let mut meta = [-99.0; 4];
            let runs = qr.line_features(&values, count as i64, &mut thresholds, &mut ends,
                &mut meta, f64::INFINITY);
            ints(out, &[runs]); f64s(out, &thresholds); ints(out, &ends); f64s(out, &meta);
            for max_error in [0.0, 0.3, 1.0, nan] {
                let mut candidates = vec![nan; 300];
                let found = qr.finder_candidates(&ends, runs, &thresholds, &values,
                    if runs > 0 { meta[2] as i64 } else { 0 }, max_error, 24.0,
                    &mut candidates, 17, f64::INFINITY);
                ints(out, &[found]); f64s(out, &candidates); f64s(out, qr.line_points.as_slice());
            }
        }
    }
}

/// Observe entire persistent CNN arenas across expired/coarse/fine transitions.
/// Dyadic inputs avoid RNG/libm variation; graph calls intentionally share state.
fn graphs(out: &mut impl Write) {
    let mut graph=CNNGraph::new();
    for pattern in 0..2 {
        for (i,value) in graph.arena.iter_mut().enumerate() {
            *value=if pattern==0 { 0.0 } else { (((i*37+i/11*13)%257) as f32-128.0)/64.0 };
        }
        flag(out,graph.run_coarse(0.0)); f32s(out,&graph.arena);
        flag(out,graph.run_coarse(f64::INFINITY)); f32s(out,&graph.arena);
        flag(out,graph.run_fine(f64::INFINITY)); f32s(out,&graph.arena);
    }
}

/// Run input kernels and deterministic state/graph sections into three files.
/// This CLI accepts the framed input path and output directory; I/O failures
/// panic so an external proof driver cannot mistake missing bytes for success.
pub fn run() {
    let args: Vec<_>=std::env::args_os().collect(); assert_eq!(args.len(),3);
    let directory=std::path::Path::new(&args[2]); std::fs::create_dir_all(directory).unwrap();
    let mut out=std::io::BufWriter::new(std::fs::File::create(directory.join("kernels.bin")).unwrap());
    kernels(std::path::Path::new(&args[1]),&mut out); out.flush().unwrap();
    let mut out=std::io::BufWriter::new(std::fs::File::create(directory.join("states.bin")).unwrap());
    states(&mut out); out.flush().unwrap();
    let mut out=std::io::BufWriter::new(std::fs::File::create(directory.join("graphs.bin")).unwrap());
    graphs(&mut out); out.flush().unwrap();
}
