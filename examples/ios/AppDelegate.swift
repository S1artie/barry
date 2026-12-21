// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import AVFoundation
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
    private let session = AVCaptureSession()
    private let captureQueue = DispatchQueue(label: "de.firehead.barry.example.capture")
    private lazy var preview = AVCaptureVideoPreviewLayer(session: session)
    private let label = UILabel()
    private lazy var scan = NativeScan(unavailable: { [weak self] epoch in
        self?.show("Barry scanner unavailable.", epoch: epoch)
    }, deliver: { [weak self] epoch, text in
        self?.show(text, epoch: epoch)
    })

    // Main-thread state.
    private var nextEpoch: UInt64 = 0
    private var activeEpoch: UInt64?
    private var permissionPending = false
    private var captureRequested = false

    // Capture-queue state, including the callback's activation identity.
    private var configured = false
    private var captureEpoch: UInt64?

    deinit { scan.close() }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        preview.videoGravity = .resizeAspectFill
        view.layer.addSublayer(preview)

        label.translatesAutoresizingMaskIntoConstraints = false
        label.backgroundColor = .black
        label.textColor = .white
        label.font = .preferredFont(forTextStyle: .title2)
        label.adjustsFontForContentSizeCategory = true
        label.textAlignment = .center
        label.numberOfLines = 0
        view.addSubview(label)
        let safe = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            label.leadingAnchor.constraint(equalTo: safe.leadingAnchor, constant: 16),
            label.trailingAnchor.constraint(equalTo: safe.trailingAnchor, constant: -16),
            label.bottomAnchor.constraint(equalTo: safe.bottomAnchor, constant: -16),
            label.topAnchor.constraint(greaterThanOrEqualTo: safe.topAnchor)
        ])
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        preview.frame = view.bounds
        guard let connection = preview.connection, connection.isVideoOrientationSupported,
              let orientation = view.window?.windowScene?.interfaceOrientation else { return }
        switch orientation {
        case .portrait: connection.videoOrientation = .portrait
        case .portraitUpsideDown: connection.videoOrientation = .portraitUpsideDown
        case .landscapeLeft: connection.videoOrientation = .landscapeLeft
        case .landscapeRight: connection.videoOrientation = .landscapeRight
        default: break
        }
    }

    func setActive(_ active: Bool) {
        if active {
            guard activeEpoch == nil else { return }
            nextEpoch += 1
            activeEpoch = nextEpoch
            scan.activate(nextEpoch)
            prepareCamera(epoch: nextEpoch)
        } else {
            guard activeEpoch != nil else { return }
            activeEpoch = nil
            captureRequested = false
            scan.activate(nil)
            label.text = nil
            captureQueue.async {
                self.captureEpoch = nil
                self.session.stopRunning()
            }
        }
    }

    private func prepareCamera(epoch: UInt64) {
        guard activeEpoch == epoch, !captureRequested else { return }
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) else {
            label.text = "No rear camera available."
            return
        }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            captureRequested = true
            label.text = "Point the camera at a barcode."
            captureQueue.async { self.startCamera(device: device, epoch: epoch) }
        case .notDetermined:
            guard !permissionPending else { return }
            permissionPending = true
            AVCaptureDevice.requestAccess(for: .video) { [weak self] _ in
                DispatchQueue.main.async {
                    guard let self = self else { return }
                    self.permissionPending = false
                    if let current = self.activeEpoch { self.prepareCamera(epoch: current) }
                }
            }
        default:
            label.text = "Camera access is off. Enable it in Settings."
        }
    }

    private func startCamera(device: AVCaptureDevice, epoch: UInt64) {
        guard scan.isActive(epoch) else { return }
        let ready = configured || configureCamera(device: device)
        guard scan.isActive(epoch) else { return }
        if ready {
            session.startRunning()
            if session.isRunning {
                captureEpoch = epoch
                DispatchQueue.main.async { [weak self] in
                    guard let self = self, self.activeEpoch == epoch else { return }
                    self.view.setNeedsLayout()
                }
                return
            }
        }
        show("Could not start the camera.", epoch: epoch)
    }

    private func configureCamera(device: AVCaptureDevice) -> Bool {
        guard let input = try? AVCaptureDeviceInput(device: device) else { return false }
        let output = AVCaptureVideoDataOutput()
        session.beginConfiguration()
        let originalPreset = session.sessionPreset
        defer {
            if !configured {
                if session.sessionPreset != originalPreset { session.sessionPreset = originalPreset }
                for output in session.outputs { session.removeOutput(output) }
                for input in session.inputs { session.removeInput(input) }
            }
            session.commitConfiguration()
        }
        guard session.canAddInput(input) else { return false }
        session.addInput(input)
        if session.canSetSessionPreset(.hd1280x720) { session.sessionPreset = .hd1280x720 }
        guard session.canAddOutput(output) else { return false }
        session.addOutput(output)

        let formats = output.availableVideoPixelFormatTypes
        let format: OSType
        if formats.contains(kCVPixelFormatType_420YpCbCr8BiPlanarFullRange) {
            format = kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
        } else if formats.contains(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) {
            format = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        } else {
            return false
        }
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: format]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: captureQueue)
        configured = true
        return true
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let epoch = captureEpoch, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        scan.submit(pixels, epoch: epoch)
    }

    private func show(_ text: String, epoch: UInt64) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self, self.activeEpoch == epoch else { return }
            self.label.text = text
        }
    }
}
