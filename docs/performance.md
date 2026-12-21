# Make Barry fast in your app

## 1. Search only for the formats you need

If your app reads only QR Code Model 2 labels, enable only QR Code and its
Model 2 subtype. For a mixed workflow, enable every format and subtype you
expect. Configure what Barry searches rather than filtering finished results:
filtering afterward doesn't save scanning work. The
[format selection reference](barcode-formats.md#format-and-subtype-selection)
links to the syntax for each binding.

## 2. Start camera analysis at 720p

Start the frames you send to Barry at **720p (1280 × 720)**. Try
**1080p (1920 × 1080)** if the smallest or most distant labels aren't resolved.
These are usually sufficient starting points, not minimums, guarantees or a
benchmark. Before making 4K the default, try bringing the label closer,
improving focus or lighting, or holding the camera still. Don't downscale away
narrow bars or modules.

If a guide box really bounds the target, submit only its crop, leaving room
for the blank margin (quiet zone) around the symbol. Map returned geometry back
by adding the crop's pixel origin, then applying the preview transform for that
frame. Use the whole frame if targets can lie outside the box.

Feed 8-bit luma or grayscale directly if your binding accepts the camera's
layout and stride. Avoid unnecessary RGB round-trips and copies, and keep
borrowed input valid and unchanged for the documented lifetime. See the
[frame and crop examples](python-desktop.md#frames-coordinates-and-two-stage-decoding)
and [CameraX frame handling](../examples/android/camerax/README.md#follow-one-frame).

## 3. Reuse a scanner and keep the preview queue short

Reuse one scanner on its allowed owner lane, off the UI thread. Submit one
frame at a time and keep at most one replaceable pending preview frame. Drop
superseded previews before costly conversion when possible. For lossless batch
work, apply backpressure instead of dropping inputs. Don't start a scanner or
thread per frame, or assume parallel scans improve throughput.

Draw overlays only on the analyzed frame with its matching transform. Stop
admitting new work and drain before closing. The
[Python live-frame example](../examples/python/README.md#asyncio-preview-differs-from-batch)
shows how preview and batch admission differ.

## 4. Set a budget and measure on target devices

Choose a scan budget for your app's responsiveness needs. A call may stop with
useful partial results: keep those reads, and don't treat an empty result as
proof that the image contains no barcode. Measure read rate and capture-to-result
latency on target devices with representative label sizes, distances and
lighting. Track conversion and queue delay separately from scanner time.

For example, compare QR-only analysis at 720p and 1080p on the same cases. Keep
720p if it meets your read-rate and latency needs. Otherwise, try the higher
resolution or improve framing, then measure again.
