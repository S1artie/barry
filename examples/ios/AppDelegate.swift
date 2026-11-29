// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import UIKit
import Barry

@UIApplicationMain
final class AppDelegate: UIResponder, UIApplicationDelegate {}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession,
               options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UINavigationController(rootViewController: ImageViewController())
        window.makeKeyAndVisible()
        self.window = window
    }
}

/// Only independent image pixels and formatted strings cross the serial worker boundary.
final class ImageViewController: UIViewController, UIDocumentPickerDelegate {
    private let worker = DispatchQueue(label: "de.firehead.barry.example.native", qos: .userInitiated)
    private let preview = UIImageView()
    private let scan = UIButton(type: .system)
    private var familySwitches: [Int: UISwitch] = [:]
    private let qrSubtypes: [(title: String, id: Int)] = [
        ("QR Model 1", BARRY_QR_MODEL_1), ("QR Model 2", BARRY_QR_MODEL_2), ("Micro QR", BARRY_QR_MICRO_QR)
    ]
    private let qrSwitches = (0..<3).map { _ in UISwitch() }
    private let pdf417Subtypes: [(title: String, id: Int)] = [
        ("Standard PDF417 (Full and Compact)", BARRY_PDF417_STANDARD), ("MicroPDF417", BARRY_PDF417_MICROPDF417)
    ]
    private let pdf417Switches = (0..<2).map { _ in UISwitch() }
    private let dataBarSubtypes: [(title: String, id: Int)] = [
        ("Omnidirectional", BARRY_DATABAR_SUBTYPE_OMNIDIRECTIONAL), ("Truncated", BARRY_DATABAR_SUBTYPE_TRUNCATED),
        ("Stacked", BARRY_DATABAR_SUBTYPE_STACKED), ("Stacked Omnidirectional", BARRY_DATABAR_SUBTYPE_STACKED_OMNIDIRECTIONAL),
        ("Limited", BARRY_DATABAR_SUBTYPE_LIMITED), ("Expanded", BARRY_DATABAR_SUBTYPE_EXPANDED),
        ("Expanded Stacked", BARRY_DATABAR_SUBTYPE_EXPANDED_STACKED)
    ]
    private let dataBarSwitches = (0..<7).map { _ in UISwitch() }
    private let dataBarReadLinkedComponent = UISwitch()
    private let retailSubtypes: [(title: String, id: Int)] = [
        ("EAN-13", BARRY_EAN_UPC_EAN_13), ("EAN-8", BARRY_EAN_UPC_EAN_8),
        ("UPC-A", BARRY_EAN_UPC_UPC_A), ("UPC-E", BARRY_EAN_UPC_UPC_E)
    ]
    private let subtypeSwitches = (0..<4).map { _ in UISwitch() }
    private let supplement = UIButton(type: .system)
    private let supplementPolicies: [(title: String, value: Int)] = [
        ("Ignore", BARRY_EAN_UPC_IGNORE), ("Read if found", BARRY_EAN_UPC_READ_IF_FOUND),
        ("Require 2 digits", BARRY_EAN_UPC_REQUIRE_2), ("Require 5 digits", BARRY_EAN_UPC_REQUIRE_5),
        ("Require 2 or 5 digits", BARRY_EAN_UPC_REQUIRE_2_OR_5)
    ]
    private var policyIndex = 0
    private let itfSubtypes: [(title: String, id: Int)] = [
        ("Standard", BARRY_ITF_STANDARD), ("IATA 2 of 5", BARRY_ITF_IATA_2_OF_5), ("ITF-14", BARRY_ITF_ITF_14)
    ]
    private let itfSwitches = (0..<3).map { _ in UISwitch() }
    private let itfMinimum = UITextField()
    private let itfMaximum = UITextField()
    private let status = UILabel()
    private let details = UITextView()
    private var generation: UInt64 = 0
    private var image: ImageInput?

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Barry Image Example"
        view.backgroundColor = .systemBackground
        navigationItem.rightBarButtonItem = UIBarButtonItem(title: "Choose Image", style: .plain,
                                                            target: self, action: #selector(chooseImage))
        preview.contentMode = .scaleAspectFit
        preview.accessibilityLabel = "Normalized scanned image"
        scan.setTitle("Scan", for: .normal)
        scan.addTarget(self, action: #selector(scanImage), for: .touchUpInside)
        scan.isEnabled = false
        let all = UIButton(type: .system), none = UIButton(type: .system)
        all.setTitle("Enable All Families", for: .normal)
        all.addTarget(self, action: #selector(enableAllFamilies), for: .touchUpInside)
        none.setTitle("Disable All Families", for: .normal)
        none.addTarget(self, action: #selector(disableAllFamilies), for: .touchUpInside)
        supplement.addTarget(self, action: #selector(chooseSupplementPolicy), for: .touchUpInside)
        configureDigitBound(itfMinimum, placeholder: "Min digits (optional)", title: "Minimum ITF digits")
        configureDigitBound(itfMaximum, placeholder: "Max digits (optional)", title: "Maximum ITF digits")
        let bounds = UIStackView(arrangedSubviews: [itfMinimum, itfMaximum])
        bounds.distribution = .fillEqually
        bounds.spacing = 8
        status.text = "Choose a PNG or JPEG. Nothing is uploaded."
        status.numberOfLines = 0
        details.isEditable = false
        details.isSelectable = true
        details.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        details.accessibilityLabel = "Complete scan results"
        let explanation = UILabel()
        explanation.numberOfLines = 0
        explanation.font = .preferredFont(forTextStyle: .footnote)
        explanation.adjustsFontForContentSizeCategory = true
        explanation.text = "Omnidirectional and Truncated share a bar pattern: either switch admits an ambiguous read. If the stacked separators cannot be distinguished, either stacked switch admits Stacked Unspecified."
        let stack = UIStackView(arrangedSubviews: [preview, scan, status, details, all, none,
            family("Code 128", BARRY_CODE_128), family("Code 39", BARRY_CODE_39), family("Code 93", BARRY_CODE_93),
            family("QR Code", BARRY_QR_CODE, qrSubtypes, qrSwitches),
            family("Data Matrix", BARRY_DATA_MATRIX),
            family("PDF417", BARRY_PDF417, pdf417Subtypes, pdf417Switches),
            family("Aztec Code", BARRY_AZTEC), family("MaxiCode", BARRY_MAXICODE),
            family("GS1 DataBar", BARRY_GS1_DATABAR, dataBarSubtypes, dataBarSwitches,
                   extra: [switchRow("Read linked component", dataBarReadLinkedComponent), explanation]),
            family("DotCode", BARRY_DOTCODE),
            family("Han Xin Code", BARRY_HAN_XIN),
            family("EAN/UPC", BARRY_EAN_UPC, retailSubtypes, subtypeSwitches, extra: [supplement]),
            family("ITF", BARRY_ITF, itfSubtypes, itfSwitches, extra: [bounds])])
        updateFormatControls()
        stack.axis = .vertical
        stack.spacing = 8
        let scroll = UIScrollView()
        scroll.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scroll)
        stack.translatesAutoresizingMaskIntoConstraints = false
        scroll.addSubview(stack)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: scroll.contentLayoutGuide.leadingAnchor, constant: 12),
            stack.trailingAnchor.constraint(equalTo: scroll.contentLayoutGuide.trailingAnchor, constant: -12),
            stack.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 8),
            stack.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -8),
            stack.widthAnchor.constraint(equalTo: scroll.frameLayoutGuide.widthAnchor, constant: -24),
            preview.heightAnchor.constraint(equalTo: scroll.frameLayoutGuide.heightAnchor, multiplier: 0.3),
            scan.heightAnchor.constraint(greaterThanOrEqualToConstant: 44),
            details.heightAnchor.constraint(greaterThanOrEqualToConstant: 160)
        ])
    }

    private func family(_ title: String, _ id: Int, _ subtypes: [(title: String, id: Int)] = [],
                        _ switches: [UISwitch] = [], extra: [UIView] = []) -> UIStackView {
        let parent = UISwitch()
        familySwitches[id] = parent
        let heading = switchRow(title, parent)
        let content = zip(subtypes, switches).map { subtype, toggle -> UIView in switchRow(subtype.title, toggle) } + extra
        guard !content.isEmpty else { return heading }
        let children = UIStackView(arrangedSubviews: content)
        children.axis = .vertical
        children.spacing = 4
        children.isLayoutMarginsRelativeArrangement = true
        children.directionalLayoutMargins = NSDirectionalEdgeInsets(top: 0, leading: 18, bottom: 0, trailing: 0)
        let group = UIStackView(arrangedSubviews: [heading, children])
        group.axis = .vertical
        return group
    }

    private func switchRow(_ title: String, _ toggle: UISwitch) -> UIStackView {
        let label = UILabel()
        label.text = title
        label.numberOfLines = 0
        label.font = .preferredFont(forTextStyle: .body)
        label.adjustsFontForContentSizeCategory = true
        label.isAccessibilityElement = false // The native switch speaks the row label and state.
        toggle.isOn = true
        toggle.accessibilityLabel = title
        toggle.setContentCompressionResistancePriority(.required, for: .horizontal)
        toggle.addTarget(self, action: #selector(changeFormats), for: .valueChanged)
        let row = UIStackView(arrangedSubviews: [label, toggle])
        row.alignment = .center
        row.spacing = 8
        row.heightAnchor.constraint(greaterThanOrEqualToConstant: 44).isActive = true
        return row
    }

    @objc private func enableAllFamilies() { setFamilies(true) }
    @objc private func disableAllFamilies() { setFamilies(false) }

    private func setFamilies(_ enabled: Bool) {
        familySwitches.values.forEach { $0.isOn = enabled }
        changeFormats()
    }

    private func configureDigitBound(_ field: UITextField, placeholder: String, title: String) {
        field.placeholder = placeholder
        field.accessibilityLabel = title
        field.borderStyle = .roundedRect
        field.keyboardType = .numbersAndPunctuation
        field.returnKeyType = .done
        field.addTarget(self, action: #selector(finishBoundEditing), for: .editingDidEndOnExit)
        field.addTarget(self, action: #selector(changeFormats), for: .editingChanged)
    }

    @objc private func finishBoundEditing() {
        view.endEditing(true)
    }

    private func updateFormatControls() {
        func enabled(_ id: Int) -> Bool { familySwitches[id]?.isOn == true }
        let retailEnabled = enabled(BARRY_EAN_UPC)
        subtypeSwitches.forEach { $0.isEnabled = retailEnabled }
        supplement.isEnabled = retailEnabled
        supplement.setTitle("Supplement: \(supplementPolicies[policyIndex].title)", for: .normal)
        let itfEnabled = enabled(BARRY_ITF)
        itfSwitches.forEach { $0.isEnabled = itfEnabled }
        itfMinimum.isEnabled = itfEnabled
        itfMaximum.isEnabled = itfEnabled
        qrSwitches.forEach { $0.isEnabled = enabled(BARRY_QR_CODE) }
        pdf417Switches.forEach { $0.isEnabled = enabled(BARRY_PDF417) }
        let dataBarEnabled = enabled(BARRY_GS1_DATABAR)
        dataBarSwitches.forEach { $0.isEnabled = dataBarEnabled }
        dataBarReadLinkedComponent.isEnabled = dataBarEnabled
    }

    @objc private func chooseSupplementPolicy() {
        let sheet = UIAlertController(title: "EAN/UPC supplement", message: "Applies only to decoding.",
                                      preferredStyle: .actionSheet)
        for (index, policy) in supplementPolicies.enumerated() {
            sheet.addAction(UIAlertAction(title: policy.title, style: .default) { [weak self] _ in
                guard let self = self, self.policyIndex != index else { return }
                self.policyIndex = index
                self.changeFormats()
            })
        }
        sheet.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        sheet.popoverPresentationController?.sourceView = supplement
        sheet.popoverPresentationController?.sourceRect = supplement.bounds
        present(sheet, animated: true)
    }

    private func selection() -> BarrySymbologySelection? {
        func bound(_ input: String, defaultValue: Int32) -> Int32? {
            if input.isEmpty { return defaultValue }
            guard input.utf8.allSatisfy({ (48...57).contains($0) }) else { return nil }
            return Int32(input)
        }
        guard let minimum = bound(itfMinimum.text ?? "", defaultValue: 0),
              let maximum = bound(itfMaximum.text ?? "", defaultValue: -1),
              maximum == -1 || minimum <= maximum else { return nil }
        let families: UInt32 = familySwitches.reduce(0) { bits, family in
            family.value.isOn ? bits | (1 << (family.key - 1)) : bits
        }
        func mask(_ subtypes: [(title: String, id: Int)], _ switches: [UISwitch]) -> UInt32 {
            zip(subtypes, switches).reduce(0) { bits, pair in
                pair.1.isOn ? bits | (1 << (pair.0.id - 1)) : bits
            }
        }
        return BarrySymbologySelection(enabled: families,
            ean_upc_subtypes: mask(retailSubtypes, subtypeSwitches),
            supplement_policy: UInt32(supplementPolicies[policyIndex].value),
            itf_subtypes: mask(itfSubtypes, itfSwitches), itf_min_length: minimum, itf_max_length: maximum,
            qr_subtypes: mask(qrSubtypes, qrSwitches), pdf417_subtypes: mask(pdf417Subtypes, pdf417Switches),
            databar_subtypes: mask(dataBarSubtypes, dataBarSwitches),
            databar_read_linked_component: dataBarReadLinkedComponent.isOn ? 1 : 0)
    }

    @objc private func chooseImage() {
        // Invalidate queued/in-flight work immediately, even before a replacement is chosen.
        generation &+= 1
        details.text = ""
        image = nil
        preview.image = nil
        scan.isEnabled = false
        status.text = "Choose a PNG or JPEG."
        let picker = UIDocumentPickerViewController(documentTypes: ["public.image"], in: .open)
        picker.allowsMultipleSelection = false
        picker.delegate = self
        present(picker, animated: true)
    }

    func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        guard let url = urls.first else { return }
        generation &+= 1
        let selectedGeneration = generation
        details.text = ""
        status.text = "Loading frame 0…"
        worker.async { [weak self] in
            let loaded = Result { try autoreleasepool { try ImageInput.load(url) } }
            DispatchQueue.main.async { [weak self] in
                guard let self = self, self.generation == selectedGeneration else { return }
                switch loaded {
                case .success(let image):
                    self.image = image
                    self.preview.image = image.preview
                    self.showReady(image)
                case .failure(let error):
                    self.show(error)
                }
            }
        }
    }

    @objc private func changeFormats() {
        updateFormatControls()
        details.text = ""
        guard let image = image else { return }
        generation &+= 1
        showReady(image)
    }

    private func showReady(_ image: ImageInput) {
        scan.isEnabled = selection() != nil
        guard scan.isEnabled else {
            status.text = "Enter valid ITF digit bounds: whole numbers, with minimum no greater than maximum."
            return
        }
        status.text = "\(image.width) × \(image.height) normalized grayscale. Ready."
    }

    @objc private func scanImage() {
        guard let image = image, let requested = selection() else { return }
        view.endEditing(true)
        let selectedGeneration = generation
        scan.isEnabled = false
        details.text = ""
        status.text = "Scanning… You can choose another image."
        worker.async { [weak self] in
            // Dispatch queues may switch threads between blocks. This single synchronous
            // block encloses create/use/draining free, with no owner saved on the queue.
            let result = Result { try autoreleasepool { try NativeScan.run(image, selection: requested) } }
            DispatchQueue.main.async { [weak self] in
                guard let self = self, self.generation == selectedGeneration else { return }
                self.scan.isEnabled = true
                switch result {
                case .success(let output):
                    self.details.text = output
                    self.status.text = "Returned. See complete/stop_reason below (zero records is valid)."
                case .failure(let error):
                    self.show(error)
                }
            }
        }
    }

    private func show(_ error: Error) {
        details.text = ""
        status.text = "Error: \(error.localizedDescription)"
        scan.isEnabled = image != nil && selection() != nil
    }
}
