// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

export interface CameraFrame {
  /** Increases with each admission within this capture session. */
  readonly id: number;
  readonly width: number;
  readonly height: number;
  /** Both buffers are exclusively borrowed until onFrame settles. */
  readonly pixels: Uint8Array;
  readonly still: HTMLCanvasElement;
  readonly budgetMs: 100;
  readonly dropped: number;
  /** Also check your own owner/settings/transform revision before presentation. */
  isCurrent(): boolean;
}

export interface CameraStop {
  (): void;
  /** Resolves after stop AND settlement of the last admitted callback. */
  readonly drained: Promise<void>;
  /** Ready callbacks skipped while the preceding frame is still in use. */
  readonly dropped: number;
}

/** Call on explicit user action. Acquisition failures reject; a failure after
 * startup (including an ended track) stops capture and emits cameraerror on
 * video. The app can still use files or explicitly request a fresh session. */
export async function startCamera(video: HTMLVideoElement,
                                  onFrame: (frame: CameraFrame) => void | Promise<void>,
                                  signal: AbortSignal): Promise<CameraStop> {
  signal.throwIfAborted();
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('Camera capture requires a secure context and getUserMedia.');
  }
  const still = video.ownerDocument.createElement('canvas');
  const ctx = still.getContext('2d', { alpha: false, willReadFrequently: true });
  if (!ctx) throw new Error('Could not allocate a canvas for video capture.');
  let pixels = new Uint8Array(0);
  let stream: MediaStream | null = null;
  let stopped = false, started = false, busy = false;
  let dropped = 0, frameId = 0, lastTime = -1;
  const useVideoCallback = typeof video.requestVideoFrameCallback === 'function';
  let ticket: number | undefined;
  let drained!: () => void, interrupt!: (reason: unknown) => void;
  const drainedPromise = new Promise<void>(resolve => { drained = resolve; });
  const interrupted = new Promise<never>((_, reject) => { interrupt = reject; });

  function stop(reason: unknown): void {
    if (stopped) return;
    stopped = true;
    signal.removeEventListener('abort', onAbort);
    video.removeEventListener('error', onVideoError);
    video.removeEventListener('ended', onTrackEnded);
    if (ticket !== undefined) {
      if (useVideoCallback) video.cancelVideoFrameCallback(ticket);
      else cancelAnimationFrame(ticket);
      ticket = undefined;
    }
    if (stream) {
      for (const track of stream.getTracks()) {
        track.removeEventListener('ended', onTrackEnded);
        track.stop();
      }
      // A late stop must never detach a replacement session's stream.
      if (video.srcObject === stream) {
        video.pause();
        video.srcObject = null;
      }
      stream = null;
    }
    if (!started) interrupt(reason);
    if (!busy) drained();
  }
  function onAbort(): void { stop(signal.reason); }
  function fail(reason: unknown): void {
    if (stopped) return;
    stop(reason);
    if (started) video.dispatchEvent(new CustomEvent('cameraerror', { detail: reason }));
  }
  function onTrackEnded(): void { fail(new Error('Camera track ended.')); }
  function onVideoError(): void { fail(video.error ?? new Error('Camera playback failed.')); }

  async function capture(width: number, height: number): Promise<void> {
    try {
      if (width > 65535 || height > 65535 || width * height > 100_000_000) {
        throw new RangeError('Camera frame exceeds scanner dimensions.');
      }
      if (still.width !== width || still.height !== height) {
        still.width = width;
        still.height = height;
      }
      if (pixels.length !== width * height) pixels = new Uint8Array(width * height);
      ctx!.drawImage(video, 0, 0, width, height);
      const image = ctx!.getImageData(0, 0, width, height);
      const rgba = image.data;
      for (let i = 0, j = 0; i < pixels.length; ++i, j += 4) {
        const y = Math.floor((299 * rgba[j]! + 587 * rgba[j + 1]! + 114 * rgba[j + 2]! + 500) / 1000);
        pixels[i] = y;
        rgba[j] = rgba[j + 1] = rgba[j + 2] = y;
      }
      ctx!.putImageData(image, 0, 0);
      const id = ++frameId;
      await onFrame({ id, width, height, pixels, still, dropped, budgetMs: 100,
        isCurrent: () => !stopped && busy && frameId === id && video.srcObject === stream });
    } catch (reason) {
      fail(reason);
    } finally {
      busy = false;
      if (stopped) drained();
    }
  }
  function schedule(): void {
    ticket = useVideoCallback ? video.requestVideoFrameCallback(tick) : requestAnimationFrame(tick);
  }
  function tick(): void {
    ticket = undefined;
    if (stopped) return;
    if (video.srcObject !== stream) { fail(new Error('Camera source replaced.')); return; }
    schedule();
    if (video.paused || video.ended || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA ||
        video.videoWidth < 1 || video.videoHeight < 1) return;
    if (!useVideoCallback) {
      if (video.currentTime === lastTime) return;
      lastTime = video.currentTime;
    }
    if (busy) { ++dropped; return; } // No pixel read, allocation or retained pending frame.
    busy = true;
    void capture(video.videoWidth, video.videoHeight);
  }

  async function acquire(): Promise<void> {
    const acquired = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
    // Permission UI can outlive the component; getUserMedia itself isn't abortable.
    if (stopped) {
      for (const track of acquired.getTracks()) track.stop();
      return;
    }
    stream = acquired;
    const tracks = acquired.getVideoTracks();
    if (!tracks.length || tracks.some(track => track.readyState === 'ended')) {
      throw new Error('The selected camera has no live video track.');
    }
    for (const track of tracks) track.addEventListener('ended', onTrackEnded);
    video.addEventListener('error', onVideoError);
    video.addEventListener('ended', onTrackEnded);
    video.muted = true;
    video.playsInline = true;
    video.srcObject = acquired;
    await video.play();
  }
  signal.addEventListener('abort', onAbort, { once: true });
  try {
    // Invalidate immediately on unmount, including while permission or play is pending.
    await Promise.race([acquire(), interrupted]);
    signal.throwIfAborted();
    if (stopped) await interrupted;
    schedule();
    started = true;
    return Object.defineProperties(() => stop(undefined), {
      drained: { value: drainedPromise }, dropped: { get: () => dropped },
    }) as CameraStop;
  } catch (reason) {
    stop(reason);
    throw reason;
  }
}
