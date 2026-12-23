// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import AVFoundation
import Barry
import UIKit

@UIApplicationMain
final class AppDelegate: UIResponder, UIApplicationDelegate {}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession,
               options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = CameraViewController()
        window.makeKeyAndVisible()
        self.window = window
    }

    func sceneDidBecomeActive(_ scene: UIScene) {
        (window?.rootViewController as? CameraViewController)?.setActive(true)
    }

    func sceneWillResignActive(_ scene: UIScene) {
        (window?.rootViewController as? CameraViewController)?.setActive(false)
    }
}

final class CameraViewController: UIViewController, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let captureQueue = DispatchQueue(label: "de.firehead.barry.example.capture")
    private let preview = UIImageView()
    private let result = UITextView()
    private let freeze = UIButton(type: .system)
    private lazy var scan = NativeScan { [weak self] epoch, image, message in
        guard let self = self, self.live.accepts(epoch), self.live.orientation == self.orientation else { return }
        self.preview.image = image.map { UIImage(cgImage: $0) }
        self.result.text = message
        self.view.setNeedsLayout()
        if image == nil { self.stop() }
    }

    // Main-thread state. A paused snapshot is refitted, never replaced by late callbacks.
    private var live = PreviewSession<AVCaptureVideoOrientation>()
    private var active = false
    private var paused = false
    private var permissionPending = false

    // Capture-queue state. An old callback cannot acquire a new activation's token.
    private var capture: (session: AVCaptureSession, output: AVCaptureVideoDataOutput, epoch: UInt64)?

    deinit { scan.close() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        view.addSubview(preview)
        result.backgroundColor = .black
        result.textColor = .white
        result.font = .preferredFont(forTextStyle: .body)
        result.adjustsFontForContentSizeCategory = true
        result.isEditable = false
        view.addSubview(result)
        #if !targetEnvironment(simulator)
        freeze.setTitle("Pause", for: .normal)
        freeze.addTarget(self, action: #selector(togglePause), for: .touchUpInside)
        view.addSubview(freeze)
        #endif
    }

    private var orientation: AVCaptureVideoOrientation {
        switch view.window?.windowScene?.interfaceOrientation {
        case .portraitUpsideDown: return .portraitUpsideDown
        case .landscapeLeft: return .landscapeLeft
        case .landscapeRight: return .landscapeRight
        default: return .portrait
        }
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        let safe = view.safeAreaLayoutGuide.layoutFrame
        #if targetEnvironment(simulator)
        result.frame = safe
        #else
        if active, !paused, let current = live.orientation, current != orientation { start() }
        let (imageArea, panel) = safe.divided(atDistance: safe.height * 0.6, from: .minYEdge)
        if let image = preview.image { preview.frame = previewRect(image.size, in: imageArea) }
        (freeze.frame, result.frame) = panel.divided(atDistance: 44, from: .minYEdge)
        #endif
    }

    @objc private func togglePause() {
        paused.toggle()
        freeze.setTitle(paused ? "Resume" : "Pause", for: .normal)
        if paused { stop() } else { start() }
    }

    func setActive(_ value: Bool) {
        guard active != value else { return }
        active = value
        paused = false
        freeze.setTitle("Pause", for: .normal)
        if active {
            start()
        } else {
            stop()
            preview.image = nil
            result.text = nil
        }
    }

    private func stop() {
        live.stop()
        scan.activate(nil)
        captureQueue.async {
            self.capture?.output.setSampleBufferDelegate(nil, queue: nil)
            self.capture?.session.stopRunning()
            self.capture = nil
        }
    }

    private func start() {
        if live.epoch != nil { stop() }
        let epoch = live.activate(orientation)
        preview.image = nil
        #if targetEnvironment(simulator)
        result.text = "Scanning bundled fixture…"
        Thread { [weak self] in
            let message = Self.scanFixture()
            DispatchQueue.main.async { [weak self] in
                guard let self = self, self.live.accepts(epoch) else { return }
                self.result.text = message
                print(message)
                fflush(stdout)
            }
        }.start()
        #else
        scan.activate(epoch)
        result.text = "Starting camera…"
        prepareCamera(epoch: epoch)
        #endif
    }

    private nonisolated static func scanFixture() -> String {
        guard let url = Bundle.main.url(forResource: "barry", withExtension: "gray"),
              let data = try? Data(contentsOf: url), data.count == 405 * 100 else {
            return "Missing or invalid barry.gray"
        }
        do {
            let report = try ScanOwner().scan(data, width: 405, height: 100, budget: 0, submitted: 0)
            for record in report.records where (record["symbology"] as? UInt32) == UInt32(BARRY_CODE_39) {
                if let text = record["text"] as? String, text.utf8.elementsEqual("BARRY".utf8) {
                    return "Code 39: \(text)\n\(report.summary)"
                }
            }
            return "Fixture mismatch · \(report.summary)"
        } catch { return "Fixture scan failed: \(error)" }
    }

    private func prepareCamera(epoch: UInt64) {
        guard live.accepts(epoch), let direction = live.orientation else { return }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            captureQueue.async { self.startCamera(direction: direction, epoch: epoch) }
        case .notDetermined:
            guard !permissionPending else { return }
            permissionPending = true
            AVCaptureDevice.requestAccess(for: .video) { [weak self] _ in
                DispatchQueue.main.async {
                    guard let self = self else { return }
                    self.permissionPending = false
                    if let current = self.live.epoch { self.prepareCamera(epoch: current) }
                }
            }
        default:
            result.text = "Camera access is off. Enable it in Settings."
        }
    }

    private func startCamera(direction: AVCaptureVideoOrientation, epoch: UInt64) {
        guard scan.isActive(epoch) else { return }
        let session = AVCaptureSession()
        let output = AVCaptureVideoDataOutput()
        defer {
            if capture == nil {
                DispatchQueue.main.async { [weak self] in
                    guard let self = self, self.live.accepts(epoch) else { return }
                    self.result.text = "Could not start the rear camera."
                }
            }
        }
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else { return }
        session.addInput(input)
        if session.canSetSessionPreset(.hd1280x720) { session.sessionPreset = .hd1280x720 }
        guard session.canAddOutput(output) else { return }
        session.addOutput(output)
        guard let connection = output.connection(with: .video), connection.isVideoOrientationSupported else { return }
        connection.videoOrientation = direction
        let supported = output.availableVideoPixelFormatTypes
        let formats = [kCVPixelFormatType_420YpCbCr8BiPlanarFullRange, kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange]
        guard let format = formats.first(where: { supported.contains($0) }), scan.isActive(epoch) else { return }
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: format]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: captureQueue)
        session.startRunning()
        if session.isRunning { capture = (session, output, epoch) }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let capture = capture, capture.output === output,
              let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        scan.submit(pixels, epoch: capture.epoch)
    }
}
