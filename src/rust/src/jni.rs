// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! JNI bridge v12, co-exported with C ABI16; uses only the VM's function table.
//!
//! Java entry -> JNI borrow -> bounded coordinator queue -> native owner -> independent
//! result -> JNI snapshots. No JNI environment/reference crosses a native thread.
//! The coordinator preserves the core's creator-thread invariant while allowing
//! serialized Java calls and close from different threads. It is a transport
//! thread, not an additional algorithm participant. Every synchronous reply is
//! sent only after the core's borrow scope has drained.
//! Invalid requests throw IllegalArgumentException; fatal owner/publication/setup
//! failures and contained Rust panics throw IllegalStateException. An already
//! pending VM exception is preserved. Value-returning entries return zero/null
//! when throwing, not an additional successful result. Java-managed output is
//! detached; a callback failure may have delivered a prefix, which is not a
//! successful result and must be discarded. Close remains available after poison.
use super::*;
use jni_sys::*;
use std::collections::HashMap;
use std::ffi::CString;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr;
use std::sync::{mpsc, Arc, LazyLock, Mutex};
use std::thread::JoinHandle;

/// Thread-local JNI access wrapper. Every method requires the current attached thread’s valid JNIEnv;
/// returned local references remain within this native entry/local frame, never in Worker.
#[derive(Clone, Copy)]
struct Env(*mut JNIEnv);
impl Env {
/// Safety: the VM function table and environment must remain valid on this attached thread; the static view is never stored or sent.
    unsafe fn table(self) -> &'static JNINativeInterface_ { &**self.0 }
    /// Inspect, without clearing, this attached thread's pending VM exception.
    /// Safety: the Env function table remains valid on the current JNI thread.
    unsafe fn pending(self) -> bool { (self.table().ExceptionCheck.unwrap())(self.0) != JNI_FALSE }
/// Stops further JNI work while a Java exception is pending; do not replace that exception.
    unsafe fn check(self) -> Result<(), Failure> {
        if self.pending() { Err(Failure::Pending) } else { Ok(()) }
    }
/// Throws only with no pending exception; sanitizes NUL for ThrowNew modified-UTF transport.
    unsafe fn throw(self, kind: &str, message: &str) {
        if self.pending() { return; }
        let name = CString::new(kind).expect("static exception class");
        let class = (self.table().FindClass.unwrap())(self.0, name.as_ptr());
        if class.is_null() { return; }
        let text = CString::new(message.replace('\0', "\\0")).expect("sanitized exception message");
        (self.table().ThrowNew.unwrap())(self.0, class, text.as_ptr());
        (self.table().DeleteLocalRef.unwrap())(self.0, class);
    }
/// Looks up a NUL-terminated class name, checking VM exceptions before using the local reference.
    unsafe fn class(self, name: &'static [u8]) -> Result<jclass, Failure> {
        let class = (self.table().FindClass.unwrap())(self.0, name.as_ptr().cast());
        self.check()?;
        if class.is_null() { return Err(Failure::Fatal("JNI class lookup failed".into())); }
        Ok(class)
    }
/// Looks up an instance callback with exact NUL-terminated JNI name/signature.
    unsafe fn method(self, class: jclass, name: &'static [u8], signature: &'static [u8]) -> Result<jmethodID, Failure> {
        let method = (self.table().GetMethodID.unwrap())(self.0, class, name.as_ptr().cast(), signature.as_ptr().cast());
        self.check()?;
        if method.is_null() { return Err(Failure::Fatal("JNI method lookup failed".into())); }
        Ok(method)
    }
/// Builds counted UTF-16 in bounded scratch and copies into VM-managed String storage.
    unsafe fn string<const LIMIT: usize>(self, text: &str) -> Result<jstring, Failure> {
        // NewString uses counted UTF-16, not modified UTF-8 or NUL termination.
        let mut units = [0u16; LIMIT];
        let mut length = 0;
        for unit in text.encode_utf16() {
            assert!(length < units.len(), "generated text exceeds JNI capacity");
            units[length] = unit;
            length += 1;
        }
        self.utf16(&units[..length])
    }

    unsafe fn utf16(self, units: &[u16]) -> Result<jstring, Failure> {
        let value = (self.table().NewString.unwrap())(self.0, units.as_ptr(), units.len() as jsize);
        self.check()?;
        if value.is_null() { return Err(Failure::Fatal("JNI string allocation failed".into())); }
        Ok(value)
    }
/// Allocates and copies a counted integer snapshot; no Rust slice escapes the call.
    unsafe fn ints(self, values: &[i32]) -> Result<jintArray, Failure> {
        let array = (self.table().NewIntArray.unwrap())(self.0, values.len() as jsize);
        self.check()?;
        if array.is_null() { return Err(Failure::Fatal("JNI array allocation failed".into())); }
        (self.table().SetIntArrayRegion.unwrap())(self.0, array, 0, values.len() as jsize, values.as_ptr());
        self.check()?; Ok(array)
    }
    /// Copies the counted PDF header, ordered ECI triples and Macro raw words
    /// directly into one Java-managed array using bounded conversion tiles.
    /// Safety: this Env belongs to the current attached thread/local frame;
    /// info is a validated independent core snapshot, never mutable decoder scratch.
    unsafe fn pdf417(self, info: &Pdf417Info) -> Result<jintArray, Failure> {
        let macro_info = info.macro_info.as_ref();
        let optional = macro_info.map(|value| value.optional_fields.as_slice()).unwrap_or(&[]);
        let header = [i32::from(info.has_text),
            match info.variant { Pdf417Variant::Full => 1, Pdf417Variant::Compact => 2, Pdf417Variant::Micro => 3 },
            i32::from(info.rows), i32::from(info.columns),
            info.error_correction_level.map_or(-1, i32::from),
            i32::from(info.error_correction_codewords), i32::from(info.corrected_codewords),
            info.eci.map_or(-1, |value| value as i32), i32::from(info.reader_initialization),
            macro_info.map_or(-1, |value| value.segment_index as i32),
            i32::from(macro_info.is_some_and(|value| value.last_segment)),
            info.eci_controls.len() as i32, optional.len() as i32];
        let count = header.len() + 3 * info.eci_controls.len() + optional.len();
        let array = (self.table().NewIntArray.unwrap())(self.0, count as jsize);
        self.check()?;
        if array.is_null() { return Err(Failure::Fatal("JNI PDF array allocation failed".into())); }
        (self.table().SetIntArrayRegion.unwrap())(self.0, array, 0, header.len() as jsize, header.as_ptr());
        self.check()?;
        let mut tile = [0_i32; 96];
        let mut offset = header.len();
        for controls in info.eci_controls.chunks(32) {
            for (index, &(position, control, assignment)) in controls.iter().enumerate() {
                tile[index * 3] = position as i32;
                tile[index * 3 + 1] = i32::from(control);
                tile[index * 3 + 2] = assignment as i32;
            }
            let length = controls.len() * 3;
            (self.table().SetIntArrayRegion.unwrap())(self.0, array, offset as jsize, length as jsize, tile.as_ptr());
            self.check()?;
            offset += length;
        }
        for words in optional.chunks(tile.len()) {
            for (index, &word) in words.iter().enumerate() { tile[index] = i32::from(word); }
            (self.table().SetIntArrayRegion.unwrap())(self.0, array, offset as jsize, words.len() as jsize, tile.as_ptr());
            self.check()?;
            offset += words.len();
        }
        Ok(array)
    }
    /// Copies the Aztec header and ordered ECI pairs into one independent Java array.
    unsafe fn aztec(self, info: &AztecInfo) -> Result<jintArray, Failure> {
        let header = [
            i32::from(info.has_text), i32::from(info.compact), i32::from(info.layers),
            i32::from(info.data_codewords), i32::from(info.corrected_codewords),
            i32::from(info.mode_corrected_codewords), info.eci_controls.len() as i32,
            i32::from(info.gs1), i32::from(info.reader_initialization), info.sequence_index,
            info.sequence_count as i32,
        ];
        let table = self.table();
        let count = header.len() + 2 * info.eci_controls.len();
        let array = (table.NewIntArray.unwrap())(self.0, count as jsize);
        self.check()?;
        if array.is_null() { return Err(Failure::Fatal("JNI Aztec array allocation failed".into())); }
        let set = table.SetIntArrayRegion.unwrap();
        set(self.0, array, 0, header.len() as jsize, header.as_ptr());
        self.check()?;
        let mut tile = [0; 64];
        let mut offset = header.len();
        for controls in info.eci_controls.chunks(32) {
            for (pair, &(position, assignment)) in tile.chunks_exact_mut(2).zip(controls) {
                pair[0] = position as i32;
                pair[1] = assignment as i32;
            }
            let length = controls.len() * 2;
            set(self.0, array, offset as jsize, length as jsize, tile.as_ptr());
            self.check()?;
            offset += length;
        }
        Ok(array)
    }

    /// Copies the bounded MaxiCode header and ECI pairs into one Java array.
    unsafe fn maxicode(self, info: &MaxiCodeInfo) -> Result<jintArray, Failure> {
        const HEADER: usize = 7;
        let controls = &info.eci_controls;
        assert!(controls.len() <= 144, "generated MaxiCode ECI exceeds JNI capacity");
        let header = [
            i32::from(info.has_text), i32::from(info.mode),
            i32::from(info.primary_corrected_codewords), i32::from(info.secondary_corrected_codewords),
            info.sequence_index, info.sequence_count as i32, controls.len() as i32,
        ];
        if controls.is_empty() { return self.ints(&header); }
        let mut wire = [0; HEADER + 2 * 144];
        wire[..HEADER].copy_from_slice(&header);
        for (pair, &(position, assignment)) in wire[HEADER..].chunks_exact_mut(2).zip(controls) {
            pair[0] = position as i32;
            pair[1] = assignment as i32;
        }
        self.ints(&wire[..HEADER + 2 * controls.len()])
    }

    /// Copies the DotCode header and counted ECI pairs.
    unsafe fn dotcode(self, info: &DotCodeInfo) -> Result<jintArray, Failure> {
        let [macro_first, macro_second] = info.macro_format.unwrap_or([0, 0]);
        let header = [
            i32::from(info.has_text), i32::from(info.rows), i32::from(info.columns),
            i32::from(info.mask), i32::from(info.corrected_codewords), i32::from(info.gs1),
            i32::from(info.reader_programming), i32::from(macro_first), i32::from(macro_second),
            i32::from(info.sequence_index.unwrap_or(0)), i32::from(info.sequence_count.unwrap_or(0)),
        ];
        let controls = &info.eci_controls;
        self.eci_packet(&header, controls)
    }

    /// Copies the Han Xin header and ordered byte offsets, including trailing ECI controls.
    unsafe fn han_xin(self, info: &HanXinInfo) -> Result<jintArray, Failure> {
        let header = [
            i32::from(info.has_text), i32::from(info.version), i32::from(info.level),
            i32::from(info.mask), i32::from(info.corrected_codewords), i32::from(info.gs1),
        ];
        self.eci_packet(&header, &info.eci_controls)
    }

    /// Writes a counted header and ECI pairs without staging a second full packet.
    unsafe fn eci_packet(self, header: &[i32], controls: &[(usize, u32)]) -> Result<jintArray, Failure> {
        if controls.is_empty() { return self.ints(header); }
        let table = self.table();
        let array = (table.NewIntArray.unwrap())(self.0, (header.len() + 2 * controls.len()) as jsize);
        self.check()?;
        if array.is_null() { return Err(Failure::Fatal("JNI ECI array allocation failed".into())); }
        let set = table.SetIntArrayRegion.unwrap();
        set(self.0, array, 0, header.len() as jsize, header.as_ptr());
        self.check()?;
        let mut tile = [0; 64];
        let mut offset = header.len();
        for controls in controls.chunks(32) {
            for (pair, &(position, assignment)) in tile.chunks_exact_mut(2).zip(controls) {
                pair[0] = position as i32;
                pair[1] = assignment as i32;
            }
            let length = controls.len() * 2;
            set(self.0, array, offset as jsize, length as jsize, tile.as_ptr());
            self.check()?;
            offset += length;
        }
        Ok(array)
    }

    /// Copies only the counted DataBar header/spans and their packed extra packet bytes.
    unsafe fn data_bar(self, info: &DataBarInfo) -> Result<(jintArray, jbyteArray), Failure> {
        use crate::databar::metadata::{MAX_PACKET_BYTES, MAX_PACKET_COUNT};
        const HEADER: usize = 5;
        let count = info.extra_packets.len();
        assert!(count <= MAX_PACKET_COUNT, "generated DataBar packet count exceeds JNI capacity");
        let header = [
            info.layout as i32, i32::from(info.data_rows), info.linkage as i32,
            info.primary_length as i32, info.secondary_offset.unwrap_or(0) as i32,
        ];
        if count == 0 { return Ok((self.ints(&header)?, self.bytes(&[])?)); }
        let mut wire = [0; HEADER + 3 * MAX_PACKET_COUNT];
        wire[..HEADER].copy_from_slice(&header);
        let mut bytes = [0; MAX_PACKET_BYTES];
        let mut start = 0;
        for (span, packet) in wire[HEADER..].chunks_exact_mut(3).zip(&info.extra_packets) {
            let len = packet.bytes.len();
            let end = start + len;
            assert!(end <= MAX_PACKET_BYTES, "generated DataBar packet bytes exceed JNI capacity");
            span[0] = match packet.identifier {
                "]e1" => 1, "]e2" => 2, _ => panic!("invalid generated DataBar packet identifier"),
            };
            span[1] = start as i32;
            span[2] = len as i32;
            bytes[start..end].copy_from_slice(&packet.bytes);
            start = end;
        }
        Ok((self.ints(&wire[..HEADER + 3 * count])?, self.bytes(&bytes[..start])?))
    }

    /// Copies an encoded carrier field, or preserves its absence as Java null.
    unsafe fn carrier_field(self, value: Option<&str>) -> Result<jstring, Failure> {
        let Some(value) = value else { return Ok(ptr::null_mut()); };
        let mut units = [0u16; 9];
        assert!(value.len() <= units.len() && value.is_ascii(), "invalid MaxiCode carrier field");
        for (unit, byte) in units.iter_mut().zip(value.bytes()) { *unit = u16::from(byte); }
        self.utf16(&units[..value.len()])
    }

/// Allocates and copies a counted coordinate snapshot in image-pixel units.
    unsafe fn doubles(self, values: &[f64]) -> Result<jdoubleArray, Failure> {
        let array = (self.table().NewDoubleArray.unwrap())(self.0, values.len() as jsize);
        self.check()?;
        if array.is_null() { return Err(Failure::Fatal("JNI array allocation failed".into())); }
        (self.table().SetDoubleArrayRegion.unwrap())(self.0, array, 0, values.len() as jsize, values.as_ptr());
        self.check()?; Ok(array)
    }
/// Allocates and copies raw payload bytes, preserving all values including zero.
    unsafe fn bytes(self, values: &[u8]) -> Result<jbyteArray, Failure> {
        let array = (self.table().NewByteArray.unwrap())(self.0, values.len() as jsize);
        self.check()?;
        if array.is_null() { return Err(Failure::Fatal("JNI array allocation failed".into())); }
        (self.table().SetByteArrayRegion.unwrap())(self.0, array, 0, values.len() as jsize, values.as_ptr().cast());
        self.check()?; Ok(array)
    }
/// Invokes the exact typed bridge callback and checks pending exceptions before continuing.
    unsafe fn call(self, output: jobject, method: jmethodID, args: &[jvalue]) -> Result<(), Failure> {
        (self.table().CallVoidMethodA.unwrap())(self.0, output, method, args.as_ptr());
        self.check()
    }
}

/// Scoped local-reference frame; popped on the same JNI thread even on Rust unwinding.
struct Frame(Env);
impl Frame {
    /// Push capacity for 24 local references; preserve the VM exception on failure.
    /// Safety: env belongs to this attached thread until the matching frame drop.
    unsafe fn new(env: Env) -> Result<Self, Failure> {
        if (env.table().PushLocalFrame.unwrap())(env.0, 24) < 0 { return Err(Failure::Pending); }
        Ok(Self(env))
    }
}
impl Drop for Frame {
    fn drop(&mut self) { unsafe { (self.0.table().PopLocalFrame.unwrap())(self.0.0, ptr::null_mut()); } }
}

#[derive(Debug)]
enum Failure { Invalid(String), Fatal(String), Pending }
impl From<ScanError> for Failure {
    fn from(error: ScanError) -> Self { Self::Invalid(error.to_string()) }
}
impl From<InitError> for Failure {
    fn from(error: InitError) -> Self {
        match error {
            InitError::InvalidExecutionOptions { .. } => ScanError::InvalidExecutionOptions.into(),
            _ => Self::Fatal(error.to_string()),
        }
    }
}
/// Own string panic text or use a diagnostic for non-string payloads; never resume the core.
fn panic_message(payload: Box<dyn std::any::Any + Send>) -> String {
    if let Some(text) = payload.downcast_ref::<String>() { text.clone() }
    else if let Some(text) = payload.downcast_ref::<&str>() { (*text).into() }
    else { "native panic with non-string payload".into() }
}
/// Contains Rust unwinding at the VM boundary and preserves an already pending Java exception.
/// Safety: env belongs to the current attached thread; action obeys JNI reference lifetimes.
unsafe fn boundary<T: Default>(env: Env, action: impl FnOnce() -> Result<T, Failure>) -> T {
    match catch_unwind(AssertUnwindSafe(action)) {
        Ok(Ok(value)) => value,
        Ok(Err(Failure::Invalid(message))) => {
            env.throw("java/lang/IllegalArgumentException", &message); T::default()
        }
        Ok(Err(Failure::Fatal(message))) => {
            env.throw("java/lang/IllegalStateException", &message); T::default()
        }
        Ok(Err(Failure::Pending)) => T::default(),
        Err(payload) => {
            env.throw("java/lang/IllegalStateException", &panic_message(payload)); T::default()
        }
    }
}

enum Core { Scanner(Scanner), Decoder(RegionDecoder) }
enum Output { Decoding(DecodingResult), Localization(LocalizationResult) }
/// Copied dispatch metadata plus a borrowed pixel address, never a transferable JNI reference.
/// The sender must retain Pixels and forbid concurrent mutation until synchronous reply/drain.
struct Input {
    // The JNI caller holds a live borrow and waits for completion or thread exit.
    address: usize, length: usize, width: u32, height: u32, stride: usize,
    operation: i32, budget: u64, symbologies: SymbologySelection, cap: u32, regions: Vec<Region>, started: f64,
}
enum Request { Run(Input), ExecutionInfo, Poison }
enum Reply { Run(Result<Output, Failure>), ExecutionInfo(Result<ExecutionInfo, Failure>), Poisoned }
/// Serialized bounded request/reply coordinator. Sender lock spans reply receipt so
/// replies cannot be consumed by the wrong caller; close removes submission and joins.
struct Worker {
    sender: Mutex<Option<mpsc::SyncSender<Request>>>,
    replies: Mutex<mpsc::Receiver<Reply>>,
    join: Mutex<Option<JoinHandle<()>>>,
}
/// Recover transport bookkeeping after mutex poisoning, not native-owner health.
/// Execution poisoning and whether the decoder may be reused are checked separately.
fn lock<T>(mutex: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|poison| poison.into_inner())
}
/// Destroys on the core’s creator thread, draining algorithm helpers even after failure.
fn dispose(core: &mut Option<Core>) -> Result<(), Failure> {
    catch_unwind(AssertUnwindSafe(|| drop(core.take())))
        .map_err(|payload| Failure::Fatal(panic_message(payload)))
}
/// Turns a panicking core into None before replying, preventing reuse of damaged scratch.
fn contain<T>(core: &mut Option<Core>, action: impl FnOnce(Option<&mut Core>) -> Result<T, Failure>) -> Result<T, Failure> {
    match catch_unwind(AssertUnwindSafe(|| action(core.as_mut()))) {
        Ok(result) => result,
        Err(payload) => {
            let message = panic_message(payload);
            let _ = dispose(core);
            Err(Failure::Fatal(message))
        }
    }
}
impl Worker {
/// Allocates the coordinator once and waits for core construction before returning a handle.
    fn new(scanner: bool, execution: ExecutionOptions) -> Result<Self, Failure> {
        let (sender, requests) = mpsc::sync_channel(1);
        let (results, replies) = mpsc::sync_channel(1);
        let (ready, initialized) = mpsc::sync_channel(1);
        let join = std::thread::Builder::new().name("barry-jni-owner".into()).spawn(move || {
            let created = catch_unwind(AssertUnwindSafe(|| {
                if scanner {
                    Scanner::try_with_execution_options(execution).map(Core::Scanner)
                } else {
                    RegionDecoder::try_with_execution_options(execution).map(Core::Decoder)
                }
            }));
            let mut core = match created {
                Ok(Ok(core)) => { let _ = ready.send(Ok(())); Some(core) }
                Ok(Err(error)) => { let _ = ready.send(Err(Failure::from(error))); return; }
                Err(payload) => { let _ = ready.send(Err(Failure::Fatal(panic_message(payload)))); return; }
            };
            while let Ok(request) = requests.recv() {
                match request {
                    Request::Run(input) => {
                        let result = contain(&mut core, |core| run(core, input));
                        if results.send(Reply::Run(result)).is_err() { break; }
                    }
                    Request::ExecutionInfo => {
                        let result = contain(&mut core, |core| match core {
                            Some(Core::Scanner(scanner)) => Ok(scanner.execution_info()),
                            Some(Core::Decoder(decoder)) => Ok(decoder.execution_info()),
                            None => Err(Failure::Fatal("native owner is poisoned".into())),
                        });
                        if results.send(Reply::ExecutionInfo(result)).is_err() { break; }
                    }
                    Request::Poison => {
                        let _ = dispose(&mut core);
                        if results.send(Reply::Poisoned).is_err() { break; }
                    }
                }
            }
            // Close is acknowledged by join only after destruction and worker drain.
            if let Err(error) = dispose(&mut core) { std::panic::resume_unwind(Box::new(format!("{error:?}"))); }
        }).map_err(|error| Failure::Fatal(format!("unable to initialize decoding workers: {error}")))?;
        match initialized.recv() {
            Ok(Ok(())) => Ok(Self { sender: Mutex::new(Some(sender)), replies: Mutex::new(replies), join: Mutex::new(Some(join)) }),
            result => {
                drop(sender); let _ = join.join();
                Err(match result { Ok(Err(error)) => error, _ => Failure::Fatal("native owner initialization failed".into()) })
            }
        }
    }
/// Holds submission serialization through the reply, which certifies pixel readers drained.
    fn run(&self, input: Input) -> Result<Output, Failure> {
        // Keep submission/reply serialized even for callers bypassing the facade.
        // Both bounded channels are allocated once per owner, never per image.
        let sender = lock(&self.sender);
        sender.as_ref().ok_or_else(|| Failure::Fatal("native owner is closed".into()))?
            .send(Request::Run(input)).map_err(|_| Failure::Fatal("native owner terminated".into()))?;
        match lock(&self.replies).recv() {
            Ok(Reply::Run(result)) => result,
            _ => Err(Failure::Fatal("native owner terminated".into())),
        }
    }
/// Queries allocation on the creator thread without image admission.
    fn execution_info(&self) -> Result<ExecutionInfo, Failure> {
        let sender = lock(&self.sender);
        sender.as_ref().ok_or_else(|| Failure::Fatal("native owner is closed".into()))?
            .send(Request::ExecutionInfo).map_err(|_| Failure::Fatal("native owner terminated".into()))?;
        match lock(&self.replies).recv() {
            Ok(Reply::ExecutionInfo(result)) => result,
            _ => Err(Failure::Fatal("native owner terminated".into())),
        }
    }
/// Synchronously disposes a failed core while keeping the registry handle closeable.
    fn poison(&self) {
        let sender = lock(&self.sender);
        let sent = sender.as_ref().map(|sender| sender.send(Request::Poison).is_ok()).unwrap_or(false);
        if sent { let _ = lock(&self.replies).recv(); }
    }
/// Closes submission and joins the native owner before acknowledging close.
    fn close(&self) -> Result<(), Failure> {
        lock(&self.sender).take();
        if let Some(join) = lock(&self.join).take() {
            join.join().map_err(|payload| Failure::Fatal(panic_message(payload)))?;
        }
        Ok(())
    }
}
impl Drop for Worker { fn drop(&mut self) { let _ = self.close(); } }

/// Opaque increasing IDs, not cast pointers; Arc retains owners during concurrent registry removal.
struct Registry { next: i64, owners: HashMap<i64, Arc<Worker>> }
static REGISTRY: LazyLock<Mutex<Registry>> = LazyLock::new(|| Mutex::new(Registry { next: 1, owners: HashMap::new() }));
/// Retain an opaque registered owner across concurrent removal; reject closed IDs.
fn owner(handle: jlong) -> Result<Arc<Worker>, Failure> {
    lock(&REGISTRY).owners.get(&handle).cloned().ok_or_else(|| Failure::Fatal("native owner is closed".into()))
}
/// Reconstructs the pixel slice only while the blocked sender retains its validated JNI borrow.
fn run(core: Option<&mut Core>, input: Input) -> Result<Output, Failure> {
    let core = core.ok_or_else(|| Failure::Fatal("native owner is poisoned".into()))?;
    // The sending thread retains the JNI borrow until this reply, including unwinds.
    let pixels = unsafe { std::slice::from_raw_parts(input.address as *const u8, input.length) };
    match (core, input.operation) {
        (Core::Scanner(scanner), 0) => Ok(Output::Decoding(scanner.scan_gray_at(pixels, input.width,
            input.height, input.stride, ScanOptions { budget_ms: input.budget, max_regions: input.cap, symbologies: Some(input.symbologies) }, input.started)?)),
        (Core::Scanner(scanner), 1) => Ok(Output::Localization(scanner.find_regions_gray_at(pixels, input.width,
            input.height, input.stride, LocalizationOptions { budget_ms: input.budget, max_regions: input.cap, symbologies: Some(input.symbologies) }, input.started)?)),
        (Core::Decoder(decoder), 2) => Ok(Output::Decoding(decoder.decode_regions_gray_at(pixels, input.width,
            input.height, input.stride, &input.regions, DecodeOptions { budget_ms: input.budget, symbologies: Some(input.symbologies) }, input.started)?)),
        _ => Err(Failure::Invalid("invalid native operation for owner".into())),
    }
}

/// JNI-thread RAII image borrow; array access may be a VM copy, direct access is borrowed.
/// The Java caller must not mutate either storage concurrently. Release uses JNI_ABORT
/// because native execution reads only; no address or VM reference survives completion.
struct Pixels { env: Env, array: jbyteArray, base: *mut jbyte, address: *const u8, length: usize }
impl Pixels {
/// Validates object kind and counted byte range before pointer addition.
    /// Safety: env/object are current-thread live JNI references for this entire borrow.
    unsafe fn acquire(env: Env, object: jobject, direct: bool, offset: i32, length: i32) -> Result<Self, Failure> {
        if object.is_null() || offset < 0 || length < 0 { return Err(ScanError::BufferTooSmall.into()); }
        if direct {
            let class = env.class(b"java/nio/ByteBuffer\0")?;
            if (env.table().IsInstanceOf.unwrap())(env.0, object, class) == JNI_FALSE {
                return Err(Failure::Invalid("a direct ByteBuffer is required".into()));
            }
            let capacity = (env.table().GetDirectBufferCapacity.unwrap())(env.0, object);
            let base = (env.table().GetDirectBufferAddress.unwrap())(env.0, object).cast::<u8>();
            env.check()?;
            if capacity < 0 || base.is_null() { return Err(Failure::Invalid("a direct ByteBuffer is required".into())); }
            if (offset as i64) + (length as i64) > capacity || capacity > isize::MAX as i64 {
                return Err(ScanError::BufferTooSmall.into());
            }
            Ok(Self { env, array: ptr::null_mut(), base: ptr::null_mut(), address: base.add(offset as usize), length: length as usize })
        } else {
            let class = env.class(b"[B\0")?;
            if (env.table().IsInstanceOf.unwrap())(env.0, object, class) == JNI_FALSE {
                return Err(Failure::Invalid("a byte array is required".into()));
            }
            let capacity = (env.table().GetArrayLength.unwrap())(env.0, object);
            if (offset as i64) + (length as i64) > capacity as i64 { return Err(ScanError::BufferTooSmall.into()); }
            let base = (env.table().GetByteArrayElements.unwrap())(env.0, object, ptr::null_mut());
            if base.is_null() {
                env.check()?;
                return Err(Failure::Fatal("unable to acquire image bytes".into()));
            }
            let pixels = Self { env, array: object, base, address: base.add(offset as usize).cast(), length: length as usize };
            env.check()?;
            Ok(pixels)
        }
    }
}
impl Drop for Pixels {
    fn drop(&mut self) {
        if !self.array.is_null() { unsafe {
            (self.env.table().ReleaseByteArrayElements.unwrap())(self.env.0, self.array, self.base, JNI_ABORT);
        } }
    }
}
/// Correlates elapsed System.nanoTime duration with native monotonic seconds,
/// never comparing unrelated epochs or restarting the budget after queueing.
unsafe fn original_entry(env: Env, started: jlong) -> Result<f64, Failure> {
    let native_now = crate::clock::perf_counter();
    let class = env.class(b"java/lang/System\0")?;
    let method = (env.table().GetStaticMethodID.unwrap())(env.0, class, b"nanoTime\0".as_ptr().cast(), b"()J\0".as_ptr().cast());
    env.check()?;
    if method.is_null() { return Err(Failure::Fatal("unable to sample Java monotonic clock".into())); }
    let now = (env.table().CallStaticLongMethodA.unwrap())(env.0, class, method, ptr::null());
    env.check()?;
    // Duration correlation, never an epoch comparison. Sampling native first
    // conservatively includes the clock-lookup overhead in already-consumed time.
    Ok(native_now - now.wrapping_sub(started).max(0) as f64 / 1_000_000_000.0)
}
/// Copies at most 128 corner tuples into separate Rust geometry storage before cross-thread dispatch.
/// Convexity/finite-coordinate validation remains the core’s responsibility.
unsafe fn geometry(env: Env, array: jdoubleArray, count: jint) -> Result<Vec<Region>, Failure> {
    if array.is_null() { return Err(ScanError::InvalidDecodingRegion.into()); }
    if count > 128 { return Err(ScanError::TooManyDecodingRegions.into()); }
    if count < 0 { return Err(ScanError::InvalidDecodingRegion.into()); }
    let length = count * 8;
    if (env.table().GetArrayLength.unwrap())(env.0, array) < length {
        return Err(ScanError::InvalidDecodingRegion.into());
    }
    let mut values = [0.; 128 * 8];
    (env.table().GetDoubleArrayRegion.unwrap())(env.0, array, 0, length, values.as_mut_ptr());
    env.check()?;
    Ok(values[..length as usize].chunks_exact(8).map(|values| {
        let mut corners = [0.; 8]; corners.copy_from_slice(values);
        Region { left: 0, top: 0, right: 0, bottom: 0, corners }
    }).collect())
}

/// Validate every selection word, including dormant nested settings.
fn requested_symbologies(mask: jint, retail: jint, policy: jint, itf: jint, min: jint, max: jint,
                        qr: jint, pdf417: jint, databar: jint, read_linked: jint) -> Result<SymbologySelection, Failure> {
    SymbologySelection::from_words(mask as u32, retail as u32, policy as u32, itf as u32, min, max,
                                    qr as u32, pdf417 as u32, databar as u32, read_linked as u32)
        .ok_or_else(|| Failure::Invalid("invalid native symbology selection".into()))
}

/// Copies into separate Java strings/arrays with bounded local frames; no scratch aliases escape.
/// Final completion is recomputed after conversion against the unchanged original entry.
/// Safety: output is the current-thread live sink with the expected bridge callback methods.
unsafe fn publish(env: Env, output: jobject, mut result: Output, started: f64, budget: u64) -> Result<(), Failure> {
    let class = (env.table().GetObjectClass.unwrap())(env.0, output);
    env.check()?;
    let finish = env.method(class, b"finish\0", b"(ZIDIIIII)V\0")?;
    match &mut result {
        Output::Decoding(result) => {
            let barcode = env.method(class, b"barcode\0", b"(Ljava/lang/String;Ljava/lang/String;IIII[DIID[I[I[B[ILjava/lang/String;[I[B[ILjava/lang/String;Ljava/lang/String;Ljava/lang/String;[I[B[I[IIII)V\0")?;
            for record in &result.barcodes {
                let _frame = Frame::new(env)?;
                let qr_storage;
                let qr: &[i32] = if let Some(info) = &record.qr_info {
                    qr_storage = [info.version,
                        match info.error_correction {
                            "L" => 0, "M" => 1, "Q" => 2, "H" => 3, "DETECTION_ONLY" => 4,
                            _ => panic!("invalid QR level"),
                        },
                        info.mask, info.corrected_codewords, info.fnc1, info.application_indicator,
                        info.sequence_index, info.sequence_count, info.sequence_parity,
                        info.subtype as jint];
                    &qr_storage
                } else { &[] };
                let dm_storage;
                let dm: &[i32] = if let Some(info) = &record.data_matrix_info {
                    dm_storage = [i32::from(info.has_text), info.rows, info.columns, info.eci, i32::from(info.gs1),
                        info.corrected_codewords, info.macro_kind, info.sequence_index, info.sequence_count,
                        info.sequence_file_id, i32::from(info.reader_programming), info.fnc1_position,
                        info.application_indicator, info.payload_bytes.len() as i32];
                    &dm_storage
                } else { &[] };
                let payload = record.data_matrix_info.as_ref().map(|info| info.payload_bytes.as_slice())
                    .or_else(|| record.pdf417_info.as_ref().map(|info| info.payload_bytes.as_slice()))
                    .or_else(|| record.aztec_info.as_ref().map(|info| info.payload_bytes.as_slice()))
                    .or_else(|| record.maxicode_info.as_ref().map(|info| info.payload_bytes.as_slice()))
                    .or_else(|| record.dotcode_info.as_ref().map(|info| info.payload_bytes.as_slice()))
                    .or_else(|| record.han_xin_info.as_ref().map(|info| info.payload_bytes.as_slice()))
                    .unwrap_or(&[]);
                let pdf = match &record.pdf417_info { Some(info) => env.pdf417(info)?, None => ptr::null_mut() };
                let macro_file_id = match record.pdf417_info.as_ref().and_then(|info| info.macro_info.as_ref()) {
                    Some(info) => env.string::<8192>(&info.file_id)?, None => ptr::null_mut(),
                };
                let (aztec, sequence_id) = match &record.aztec_info {
                    Some(info) => (env.aztec(info)?, env.bytes(&info.sequence_id_bytes)?),
                    None => (ptr::null_mut(), ptr::null_mut()),
                };
                let (maxicode, postal_code, country_code, service_class) = match &record.maxicode_info {
                    Some(info) => (env.maxicode(info)?,
                        env.carrier_field(info.postal_code.as_deref())?,
                        env.carrier_field(info.country_code.as_deref())?,
                        env.carrier_field(info.service_class.as_deref())?),
                    None => (ptr::null_mut(), ptr::null_mut(), ptr::null_mut(), ptr::null_mut()),
                };
                let (data_bar, data_bar_bytes) = match &record.data_bar_info {
                    Some(info) => env.data_bar(info)?,
                    None => (ptr::null_mut(), ptr::null_mut()),
                };
                let dotcode = match &record.dotcode_info {
                    Some(info) => env.dotcode(info)?,
                    None => ptr::null_mut(),
                };
                let han_xin = match &record.han_xin_info {
                    Some(info) => env.han_xin(info)?,
                    None => ptr::null_mut(),
                };
                let (retail_subtype, retail_length) = record.ean_upc_info
                    .map_or((0, 0), |info| (info.subtype as jint, jint::from(info.supplement_length)));
                let itf_subtype = record.itf_info.map_or(0, |info| info.subtype as jint);
                let text = if record.han_xin_info.is_some() {
                    env.string::<{ crate::hanxin::MAX_TEXT_BYTES }>(&record.text)?
                } else {
                    env.string::<8192>(&record.text)?
                };
                let args = [jvalue { l: text }, jvalue { l: env.string::<32>(&record.symbology)? },
                    jvalue { i: record.left as i32 }, jvalue { i: record.top as i32 }, jvalue { i: record.right as i32 },
                    jvalue { i: record.bottom as i32 }, jvalue { l: env.doubles(&record.corners)? },
                    jvalue { i: record.votes as i32 }, jvalue { i: record.scanlines as i32 }, jvalue { d: record.fit_error },
                    jvalue { l: env.ints(&qr)? }, jvalue { l: env.ints(&dm)? }, jvalue { l: env.bytes(payload)? },
                    jvalue { l: pdf }, jvalue { l: macro_file_id },
                    jvalue { l: aztec }, jvalue { l: sequence_id }, jvalue { l: maxicode },
                    jvalue { l: postal_code }, jvalue { l: country_code }, jvalue { l: service_class },
                    jvalue { l: data_bar }, jvalue { l: data_bar_bytes }, jvalue { l: dotcode },
                    jvalue { l: han_xin },
                    jvalue { i: retail_subtype }, jvalue { i: retail_length }, jvalue { i: itf_subtype }];
                env.call(output, barcode, &args)?;
            }
            result.finish_at(started, budget);
            env.call(output, finish, &[jvalue { z: u8::from(result.complete) },
                jvalue { i: result.stop_reason as i32 }, jvalue { d: result.localization_ms },
                jvalue { i: result.execution.available_cpus as jint },
                jvalue { i: result.execution.participant_limit as jint },
                jvalue { i: result.execution.pool_helpers as jint },
                jvalue { i: result.execution.participants_used as jint },
                jvalue { i: result.execution.peak_participants as jint }])
        }
        Output::Localization(result) => {
            let region = env.method(class, b"region\0", b"(IIII[D)V\0")?;
            for record in &result.regions {
                let _frame = Frame::new(env)?;
                env.call(output, region, &[jvalue { i: record.left as i32 }, jvalue { i: record.top as i32 },
                    jvalue { i: record.right as i32 }, jvalue { i: record.bottom as i32 }, jvalue { l: env.doubles(&record.corners)? }])?;
            }
            result.finish_at(started, budget);
            env.call(output, finish, &[jvalue { z: u8::from(result.complete) },
                jvalue { i: result.stop_reason as i32 }, jvalue { d: 0. },
                jvalue { i: result.execution.available_cpus as jint },
                jvalue { i: result.execution.participant_limit as jint },
                jvalue { i: result.execution.pool_helpers as jint },
                jvalue { i: result.execution.participants_used as jint },
                jvalue { i: result.execution.peak_participants as jint }])
        }
    }
}

/// Returns ABI16 without dereferencing the supplied JNI environment.
#[no_mangle]
pub extern "system" fn Java_de_firehead_barry_internal_NativeBridge_abiVersion(_: *mut JNIEnv, _: jclass) -> jint { 16 }
/// Returns JNI bridge protocol version 12 independently of native ABI.
#[no_mangle]
pub extern "system" fn Java_de_firehead_barry_internal_NativeBridge_bridgeVersion(_: *mut JNIEnv, _: jclass) -> jint { 12 }
/// Returns the core options contract version without creating a native owner.
#[no_mangle]
pub extern "system" fn Java_de_firehead_barry_internal_NativeBridge_optionsContractVersion(_: *mut JNIEnv, _: jclass) -> jint {
    OPTIONS_CONTRACT_VERSION as jint
}
/// Returns the exact supported family bits (`0xfee70`) without retired family IDs.
#[no_mangle]
pub extern "system" fn Java_de_firehead_barry_internal_NativeBridge_supportedSymbologyMask(_: *mut JNIEnv, _: jclass) -> jint {
    SymbologySet::ALL.bits() as jint
}
/// Creates an opaque nonzero owner ID; zero on exception, never a native pointer.
/// Auto=0 selects min(2, available CPUs). Positive caller-inclusive limits may
/// exceed two but must not exceed available CPUs; negative/oversized limits
/// throw IllegalArgumentException. Setup/worker failures throw IllegalStateException.
/// scanner!=JNI_FALSE selects whole-image scan/localize; false selects supplied
/// decoding only. Construction allocates scratch/helpers outside image budgets.
/// The coordinator serializes calls from attached Java threads; no creator-Java-
/// thread restriction is imposed. Close this ID to release/drain native ownership.
/// # Safety
/// raw must be the current attached thread’s valid JNIEnv. No local reference is retained.
#[no_mangle]
pub unsafe extern "system" fn Java_de_firehead_barry_internal_NativeBridge_create(raw: *mut JNIEnv, _: jclass, scanner: jboolean, max_participants: jint) -> jlong {
    let env = Env(raw);
    boundary(env, || {
        if max_participants < 0 {
            return Err(Failure::Invalid("maxParticipants must be nonnegative (0 selects Auto)".into()));
        }
        let worker = Arc::new(Worker::new(scanner != JNI_FALSE,
            ExecutionOptions { max_participants: max_participants as usize })?);
        let mut registry = lock(&REGISTRY);
        let handle = registry.next;
        registry.next = handle.checked_add(1).ok_or_else(|| Failure::Fatal("native handle space exhausted".into()))?;
        registry.owners.insert(handle, worker);
        Ok(handle)
    })
}
/// Returns a new Java-managed `int[5]` in order: available CPUs, caller-inclusive
/// participant limit, process-wide helper capacity, distinct participants used,
/// peak simultaneous participants. This performs no inference or metric reset.
/// Unknown/closed/poisoned owners throw IllegalStateException; allocation failures
/// preserve the pending VM exception. Null on exception is not an empty result.
/// # Safety
/// raw must be the current attached thread’s valid JNIEnv.
#[no_mangle]
pub unsafe extern "system" fn Java_de_firehead_barry_internal_NativeBridge_executionInfo(
    raw: *mut JNIEnv, _: jclass, handle: jlong,
) -> jintArray {
    let env = Env(raw);
    boundary(env, || {
        let info = owner(handle)?.execution_info()?;
        env.ints(&[info.available_cpus as jint, info.participant_limit as jint,
            info.pool_helpers as jint, info.participants_used as jint, info.peak_participants as jint])
    })
}
/// Removes the ID, closes submission and joins/drains the owner; repeated close is a no-op.
/// Unknown IDs, including zero, are also no-ops. Close may run on a different
/// attached thread; it waits for admitted synchronous work and reader draining.
/// Subsequent processing/query rejects the removed ID. A destruction/join failure
/// throws IllegalStateException; any already pending VM exception is preserved.
/// # Safety
/// raw must be the current attached thread’s valid JNIEnv.
#[no_mangle]
pub unsafe extern "system" fn Java_de_firehead_barry_internal_NativeBridge_close(raw: *mut JNIEnv, _: jclass, handle: jlong) {
    boundary(Env(raw), || {
        let worker = lock(&REGISTRY).owners.remove(&handle);
        if let Some(worker) = worker { worker.close()?; }
        Ok(())
    })
}
/// Synchronously processes grayscale operation 0=scan, 1=localize, 2=supplied decode.
/// Operations 0/1 require a scanner ID; operation 2 requires a decoder ID.
/// Dimensions are 1–65535, area at most 100 million; stride is bytes >= width.
/// The counted range needs only (height-1)*stride+width bytes, not final padding.
/// object must be byte[] when direct=false or a direct ByteBuffer when true;
/// nonnegative offset/length select bytes within its full capacity independently
/// of ByteBuffer position/limit. Array access may use a VM copy; direct bytes
/// are borrowed. Both must remain unchanged until the synchronous call returns.
/// budget is nonnegative long milliseconds: zero Unlimited, positive values
/// retain their full range without a 1000-ms ceiling. cap is always 1–128,
/// including supplied decoding where region_count, not cap, limits results.
/// The family mask uses bit (family ID-1). Zero validates without searching.
/// Retired family bits, unknown subtype bits and unknown supplement policies reject the request.
/// The DataBar linked-component word is always validated: 0 reads the primary only, 1 attempts both.
/// For operation 2, corners is nonnull even for count zero and contains at least
/// 8*region_count doubles; count is 0–128. Each eight-value x,y tuple follows
/// a finite strictly convex perimeter with area >1e-9 square pixels. Winding
/// and start are canonicalized; outside-image coordinates are accepted unclipped.
/// For operations 0/1, corners and region_count are ignored. Every supplied
/// quadrilateral is validated even for an empty format set or expired deadline.
/// original is the unchanged Java public-entry System.nanoTime sample; lock/
/// queue waits, validation, conversion and draining all spend that same deadline.
/// A valid 1-ms request returns empty deadline output after validation. Successful
/// deadline/region/work limits retain only finished records, not transport errors.
/// Returned strings/arrays are independent snapshots, not input/scratch aliases.
/// Invalid input throws IllegalArgumentException without poisoning. Fatal native/
/// publication failure throws IllegalStateException (or preserves a pending VM
/// exception), drains readers and poisons the owner until close; discard any
/// callbacks already delivered by a failed publication.
///
/// The nonnull output sink supplies instance callbacks matching Java's `NativeBridge.ResultSink`.
/// `barcode` receives text, canonical type, clipped bounds, eight canonical corners, votes,
/// scanlines, fit residual, QR/DM headers and exact DM/PDF/Aztec/MaxiCode payload bytes.
/// Optional PDF, Aztec, MaxiCode and DataBar packets and their extra strings/bytes are null when absent.
/// QR ints are empty when absent, otherwise ten values: version, level (L=0,
/// M=1,Q=2,H=3,DETECTION_ONLY=4), mask, corrections, FNC1, application indicator,
/// append index, count, parity, physical subtype ID. DM ints are empty when
/// absent, otherwise fourteen values:
/// has_text, rows, columns, ECI, GS1, corrections, Macro kind, append index/count/
/// file ID, reader programming, FNC1 position, application indicator, byte length.
/// Their ranges/absence/text policy follow QRInfo/DataMatrixInfo; booleans are
/// 0/1. Text may contain NUL/controls and DM text is empty when has_text=0.
/// PDF header has13 integers: has_text, variant1/2/3, rows, columns, correction
/// level(-1 for Micro), parity, corrections, last charset(-1 absent), reader-init,
/// Macro index(-1 absent), Macro last, ECI count, optional-word count. Ordered
/// ECI(offset,control,assignment) triples follow, then raw Macro words. Only
/// counted prefixes cross the boundary; field ranges follow Pdf417Info.
/// Aztec passes the eleven-word header, ordered ECI pairs and a separate append ID array.
/// MaxiCode passes a seven-word header (has_text, mode, primary/secondary corrections,
/// append index/count, ECI count) then ordered offset/assignment pairs. The three carrier
/// strings are null outside modes 2/3.
/// DataBar passes a five-word header (layout 1..7, primary data rows, linkage 0..3,
/// primary byte length, ordinary secondary byte offset with zero absent) and then
/// ordered identifier (1=]e1, 2=]e2), byte offset, byte length triples. Spans count
/// ranges into a separate packed byte array. The common text is always available;
/// physical votes/scanlines count complete primary samples, not upper rows.
/// The two EAN/UPC integers carry subtype and suffix length; the last integer
/// carries the ITF subtype ID, or zero outside that family.
/// region "(IIII[D)V" receives clipped bounds and eight canonical corners.
/// finish "(ZIDIIIII)V" receives complete, stop code (LocalizationStop),
/// localization milliseconds, then the same five execution metrics/order as
/// executionInfo. Native localization time is the union of active localization
/// intervals, excluding validation/inactive waits, and is zero for supplied
/// decoding/localization-only publication. complete is true only for fixed-pass
/// completion, not exhaustive coverage. No elapsed-ms callback parameter exists;
/// the Java facade measures whole-call elapsed time. finish follows all record
/// callbacks; callbacks are synchronous on the entry's attached thread.
/// # Safety
/// raw and all objects must be valid current-thread JNI references of the declared
/// bridge types. The caller keeps the selected bytes alive and unmodified through
/// return; output callbacks must match the NativeBridge sink signatures.
#[no_mangle]
pub unsafe extern "system" fn Java_de_firehead_barry_internal_NativeBridge_process(raw: *mut JNIEnv, _: jclass,
    handle: jlong, object: jobject, direct: jboolean, offset: jint, length: jint,
    width: jint, height: jint, stride: jint, operation: jint, budget: jlong, symbology_mask: jint,
    ean_upc_subtypes: jint, supplement_policy: jint,
    itf_subtypes: jint, itf_min_length: jint, itf_max_length: jint,
    qr_subtypes: jint, pdf417_subtypes: jint, databar_subtypes: jint,
    databar_read_linked_component: jint, cap: jint,
    corners: jdoubleArray, region_count: jint, original: jlong, output: jobject,
) {
    let env = Env(raw);
    boundary(env, || {
        let worker = owner(handle)?;
        let action = catch_unwind(AssertUnwindSafe(|| {
            let _frame = Frame::new(env)?;
            let started = original_entry(env, original)?;
            if output.is_null() { return Err(Failure::Invalid("result sink is required".into())); }
            if width <= 0 || height <= 0 || width > 65535 || height > 65535 || (width as i64) * (height as i64) > 100_000_000 {
                return Err(ScanError::InvalidDimensions.into());
            }
            if stride < width { return Err(ScanError::InvalidStride.into()); }
            if length < 0 || ((height - 1) as i64) * (stride as i64) + width as i64 > length as i64 {
                return Err(ScanError::BufferTooSmall.into());
            }
            if !(0..=2).contains(&operation) { return Err(Failure::Invalid("invalid native operation".into())); }
            if budget < 0 || !(1..=128).contains(&cap) {
                return Err(if operation == 1 { ScanError::InvalidLocalizationOptions } else { ScanError::InvalidDecodingOptions }.into());
            }
            let symbologies = requested_symbologies(symbology_mask, ean_upc_subtypes, supplement_policy,
                itf_subtypes, itf_min_length, itf_max_length,
                qr_subtypes, pdf417_subtypes, databar_subtypes, databar_read_linked_component)?;
            let regions = if operation == 2 { geometry(env, corners, region_count)? } else { Vec::new() };
            let result = {
                let pixels = Pixels::acquire(env, object, direct != JNI_FALSE, offset, length)?;
                worker.run(Input { address: pixels.address as usize, length: pixels.length,
                    width: width as u32, height: height as u32, stride: stride as usize, operation,
                    budget: budget as u64, symbologies, cap: cap as u32, regions, started })?
            }; // JNI_ABORT releases array before Java output allocation.
            publish(env, output, result, started, budget as u64)
        }));
        match action {
            Ok(Ok(())) => Ok(()),
            Ok(Err(error @ Failure::Invalid(_))) => Err(error),
            Ok(Err(error)) => { worker.poison(); Err(error) }
            Err(payload) => { worker.poison(); Err(Failure::Fatal(panic_message(payload))) }
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn jni12_rejects_retired_families_and_invalid_dormant_nested_options() {
        assert_eq!(requested_symbologies(0xfee70, 15, 0, 7, 0, -1, 7, 3, 127, 1).unwrap(),
                   SymbologySelection::default());
        let mixed = requested_symbologies(0x60000, 8, 3, 2, 5, 5, 4, 2, 10, 0).unwrap();
        assert_eq!(mixed.enabled, SymbologySet::EMPTY.with(Symbology::Itf).with(Symbology::EanUpc));
        assert_eq!(mixed.ean_upc.subtypes.bits(), 8);
        assert_eq!(mixed.ean_upc.supplement, SupplementPolicy::Require5);
        assert!(mixed.itf.accepts(ItfSubtype::Iata2Of5, 5));
        assert!(!mixed.itf.accepts(ItfSubtype::Standard, 5));
        assert!(!mixed.itf.accepts(ItfSubtype::Iata2Of5, 4));
        assert_eq!(mixed.qr_subtypes.bits(), 4);
        assert_eq!(mixed.pdf417_subtypes.bits(), 2);
        assert_eq!(mixed.databar_subtypes.bits(), 10);
        assert!(!mixed.databar_read_linked_component);
        for read_linked in [-1, 2] {
            assert!(matches!(requested_symbologies(0, 15, 0, 7, 0, -1, 7, 3, 127, read_linked),
                             Err(Failure::Invalid(_))));
        }
        for (mask, retail, policy, itf, min, max, qr, pdf417, databar) in [
            (-1, 15, 0, 7, 0, -1, 7, 3, 127),
            (0x3fff0, 15, 0, 7, 0, -1, 7, 3, 127),
            (0x1000, 15, 0, 7, 0, -1, 7, 3, 127),
            (0, -1, 0, 7, 0, -1, 7, 3, 127),
            (0, 16, 0, 7, 0, -1, 7, 3, 127),
            (0, 15, -1, 7, 0, -1, 7, 3, 127),
            (0, 15, 5, 7, 0, -1, 7, 3, 127),
            (0, 15, 0, 8, 0, -1, 7, 3, 127),
            (0, 15, 0, 7, -1, -1, 7, 3, 127),
            (0, 15, 0, 7, 0, -2, 7, 3, 127),
            (0, 15, 0, 7, 5, 4, 7, 3, 127),
            (0, 15, 0, 7, 0, -1, 8, 3, 127),
            (0, 15, 0, 7, 0, -1, 7, 4, 127),
            (0, 15, 0, 7, 0, -1, 7, 3, 128),
            (0, 15, 0, 7, 0, -1, 7, 3, -1),
        ] {
            assert!(matches!(requested_symbologies(mask, retail, policy, itf, min, max, qr, pdf417, databar, 1),
                             Err(Failure::Invalid(_))));
        }
    }


    #[test]
    fn invalid_owner_options_are_not_fatal_setup_failures() {
        let oversized = ExecutionOptions { max_participants: usize::MAX };
        for scanner in [true, false] {
            assert!(matches!(Worker::new(scanner, oversized), Err(Failure::Invalid(message))
                if message == ScanError::InvalidExecutionOptions.to_string()));
        }
        assert!(matches!(Failure::from(InitError::PoolFailed), Failure::Fatal(_)));
        assert!(matches!(Failure::from(InitError::WorkerSetup), Failure::Fatal(_)));
    }

    #[test]
    fn native_unwind_drains_and_consumes_only_failed_owner() {
        let mut core = Some(Core::Decoder(RegionDecoder::new()));
        let error: Result<(), Failure> = contain(&mut core, |core| {
            let Some(Core::Decoder(decoder)) = core else { unreachable!() };
            decoder.execution.with_call(|| panic!("contained native owner failure"))
        });
        assert!(matches!(error, Err(Failure::Fatal(message)) if message == "contained native owner failure"));
        assert!(core.is_none());
        let pixels = [255u8; 11];
        let healthy = Worker::new(false, ExecutionOptions::default()).expect("independent decoder");
        let output = healthy.run(Input {
            address: pixels.as_ptr() as usize, length: pixels.len(), width: 5, height: 2,
            stride: 6, operation: 2, budget: 0, symbologies: SymbologySelection::default(),
            cap: 128, regions: Vec::new(),
            started: crate::clock::perf_counter(),
        }).expect("independent owner remains usable");
        assert!(matches!(output, Output::Decoding(result) if result.complete && result.barcodes.is_empty() && result.localization_ms == 0.0));
        healthy.close().expect("drained close");
        healthy.close().expect("idempotent close");
    }

    #[test]
    fn poisoned_coordinator_refuses_reuse_without_touching_input() {
        let owner = Arc::new(Worker::new(false, ExecutionOptions::default()).expect("decoder"));
        owner.poison();
        let other_thread = Arc::clone(&owner);
        let result = std::thread::spawn(move || {
            let pixels = [255u8; 11];
            other_thread.run(Input {
                address: pixels.as_ptr() as usize, length: pixels.len(), width: 5, height: 2,
                stride: 6, operation: 2, budget: 0, symbologies: SymbologySelection::default(),
                cap: 128, regions: Vec::new(),
                started: crate::clock::perf_counter(),
            })
        }).join().expect("calling thread");
        assert!(matches!(result, Err(Failure::Fatal(message)) if message == "native owner is poisoned"));
        owner.close().expect("close from a different Java-equivalent thread");
    }

    fn worker_pixels(worker: &Worker, image: &crate::pdf417::test_images::Raster,
        operation: i32, regions: Vec<Region>) -> Output
    {
        // run() is synchronous; the image storage remains alive until the Rust
        // owner replies. No JVM, JNIEnv, bridge serializer or Java code executes.
        worker.run(Input { address: image.pixels.as_ptr() as usize, length: image.pixels.len(),
            width: image.width, height: image.height, stride: image.stride,
            operation, budget: 0, symbologies: requested_symbologies(0x20670, 15, 0, 7, 0, -1, 7, 3, 127, 1).unwrap(),
            cap: 32, regions, started: crate::clock::perf_counter() })
            .expect("healthy Rust JNI owner")
    }

    #[test]
    fn worker_existing_families_reject_pdf_payloads_from_scan_and_localization_geometry() {
        use crate::pdf417::test_images;
        let scanner = Worker::new(true, ExecutionOptions::default()).expect("actual Rust JNI scanner constructor");
        let decoder = Worker::new(false, ExecutionOptions::default()).expect("actual Rust JNI decoder constructor");
        for index in [0, 1, 2] {
            let (image, region) = test_images::pdf(index);
            for output in [
                worker_pixels(&scanner, &image, 0, Vec::new()),
                worker_pixels(&decoder, &image, 2, vec![region.clone()]),
            ] {
                let Output::Decoding(result) = output else { panic!("expected decoding"); };
                assert!(result.barcodes.is_empty(), "JNI admitted stacked fixture {index}");
                assert_ne!(result.stop_reason, LocalizationStop::Deadline);
            }
            let Output::Localization(result) = worker_pixels(&scanner, &image, 1, Vec::new())
                else { panic!("expected localization"); };
            // The existing CNN can propose stacked-looking geometry; only
            // recognition admission is format-specific.
            let Output::Decoding(decoded) = worker_pixels(&decoder, &image, 2, result.regions)
                else { panic!("expected supplied decoding"); };
            assert!(decoded.barcodes.is_empty(), "JNI admitted PDF through learned geometry");
        }
        let (image, region) = test_images::ean8();
        for output in [
            worker_pixels(&scanner, &image, 0, Vec::new()),
            worker_pixels(&decoder, &image, 2, vec![region.clone()]),
        ] {
            let Output::Decoding(result) = output else { panic!("expected decoding"); };
            assert_eq!(result.barcodes.len(), 1);
            let barcode = &result.barcodes[0];
            assert_eq!((&*barcode.symbology, &*barcode.text), ("EAN_UPC", "96385074"));
            assert_eq!(barcode.ean_upc_info.unwrap().subtype, EanUpcSubtype::Ean8);
            assert!(barcode.pdf417_info.is_none());
            assert!(test_images::body_iou(&barcode.corners, &region) >= 0.8);
        }
        let Output::Localization(result) = worker_pixels(&scanner, &image, 1, Vec::new())
            else { panic!("expected localization"); };
        assert!(result.regions.iter().any(|r| test_images::body_iou(&r.corners, &region) >= 0.8));
        decoder.close().expect("drained decoder close");
        scanner.close().expect("drained scanner close");
    }
}
