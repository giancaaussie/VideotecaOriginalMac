import AppKit
import Combine
import SwiftUI

private struct NativeProgressConfiguration {
    let accent: NSColor
    let neutral: NSColor
    let scale: CGFloat
    let compact: Bool
    let duration: Double
}

/// Keeps periodic progress changes out of SwiftUI's layout graph. The native
/// view updates its labels and layers directly from `PlaybackProgressState`.
struct PlayerProgressBar: NSViewRepresentable {
    let accent: Color
    var neutral: Color = .secondary
    var scale: CGFloat = 1
    var compact = false

    static let trackWidth: CGFloat = 400
    static let sideSlotWidth: CGFloat = 80
    static let preferredWidth: CGFloat = trackWidth + 2 * (sideSlotWidth + 8)

    @EnvironmentObject private var playbackManager: PlaybackManager

    func makeNSView(context: Context) -> NativePlayerProgressView {
        NativePlayerProgressView(playbackManager: playbackManager)
    }

    func updateNSView(_ view: NativePlayerProgressView, context: Context) {
        view.configure(NativeProgressConfiguration(
            accent: NSColor(accent),
            neutral: NSColor(neutral),
            scale: scale,
            compact: compact,
            duration: playbackManager.currentTrack?.duration ?? 0
        ))
    }
}

final class NativePlayerProgressView: NSView {
    private weak var playbackManager: PlaybackManager?
    private var progressSubscription: AnyCancellable?
    private var trackingArea: NSTrackingArea?

    private let elapsedLabel = NSTextField(labelWithString: "0:00")
    private let trailingLabel = NSTextField(labelWithString: "0:00")
    private let trackLayer = CALayer()
    private let fillLayer = CALayer()
    private let thumbLayer = CALayer()

    private var accent = NSColor.controlAccentColor
    private var neutral = NSColor.secondaryLabelColor
    private var scale: CGFloat = 1
    private var compact = false
    private var duration: Double = 0
    private var currentTime: Double = 0
    private var isDragging = false
    private var isHovering = false
    private var trackID: UUID?

    // MARK: - Lifecycle

    init(playbackManager: PlaybackManager) {
        self.playbackManager = playbackManager
        super.init(frame: .zero)
        setup()
        progressSubscription = playbackManager.playbackProgressState.$currentTime
            .removeDuplicates()
            .receive(on: RunLoop.main)
            .sink { [weak self] time in
                self?.setProgress(time, animated: true)
            }
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { nil }

    override var intrinsicContentSize: NSSize {
        NSSize(width: NSView.noIntrinsicMetric, height: 14 * scale)
    }

    // MARK: - Configuration

    fileprivate func configure(_ configuration: NativeProgressConfiguration) {
        let nextTrackID = playbackManager?.currentTrack?.id
        if nextTrackID != trackID {
            trackID = nextTrackID
            isDragging = false
            currentTime = playbackManager?.playbackProgressState.currentTime ?? 0
        }
        accent = configuration.accent
        neutral = configuration.neutral
        if scale != configuration.scale {
            scale = configuration.scale
            invalidateIntrinsicContentSize()
        }
        compact = configuration.compact
        duration = configuration.duration
        updateLabelStyle()
        updateColors()
        updateLabels()
        setProgress(currentTime, animated: false)
    }

    private func setup() {
        wantsLayer = true
        layer?.masksToBounds = false

        for label in [elapsedLabel, trailingLabel] {
            label.alignment = label === elapsedLabel ? .right : .left
            addSubview(label)
        }
        updateLabelStyle()

        layer?.addSublayer(trackLayer)
        layer?.addSublayer(fillLayer)
        layer?.addSublayer(thumbLayer)
        updateColors()
    }

    // MARK: - Layout

    override func layout() {
        super.layout()
        let sideWidth = sideSlotWidth
        elapsedLabel.frame = NSRect(x: 0, y: 0, width: sideWidth, height: bounds.height)
        trailingLabel.frame = NSRect(x: bounds.width - sideWidth, y: 0, width: sideWidth, height: bounds.height)
        setProgress(currentTime, animated: false)
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let trackingArea { removeTrackingArea(trackingArea) }
        let area = NSTrackingArea(
            rect: trackFrame.insetBy(dx: -4, dy: -3),
            options: [.activeInKeyWindow, .mouseEnteredAndExited],
            owner: self
        )
        addTrackingArea(area)
        trackingArea = area
    }

    // MARK: - Interaction

    override func mouseEntered(with event: NSEvent) {
        guard duration > 0 else { return }
        isHovering = true
        updateThumbVisibility()
    }

    override func mouseExited(with event: NSEvent) {
        isHovering = false
        updateThumbVisibility()
    }

    override func mouseDown(with event: NSEvent) {
        guard duration > 0,
              trackFrame.insetBy(dx: -4, dy: -3).contains(convert(event.locationInWindow, from: nil)) else { return }
        isDragging = true
        updateProgress(at: convert(event.locationInWindow, from: nil).x)
    }

    override func mouseDragged(with event: NSEvent) {
        guard isDragging else { return }
        updateProgress(at: convert(event.locationInWindow, from: nil).x)
    }

    override func mouseUp(with event: NSEvent) {
        guard isDragging else { return }
        updateProgress(at: convert(event.locationInWindow, from: nil).x)
        isDragging = false
        updateThumbVisibility()
        playbackManager?.seekTo(time: currentTime)
    }

    // MARK: - Progress

    private var trackFrame: CGRect {
        let sideWidth = sideSlotWidth
        let spacing = 8 * scale
        let trackHeight = 4 * scale
        return CGRect(
            x: sideWidth + spacing,
            y: (bounds.height - trackHeight) / 2,
            width: max(0, bounds.width - 2 * (sideWidth + spacing)),
            height: trackHeight
        )
    }

    private var sideSlotWidth: CGFloat {
        compact ? 50 * scale : PlayerProgressBar.sideSlotWidth
    }

    private var thumbSize: CGFloat {
        compact ? 10 * scale : 12
    }

    private func updateProgress(at x: CGFloat) {
        let frame = trackFrame
        guard frame.width > 0 else { return }
        let fraction = min(1, max(0, (x - frame.minX) / frame.width))
        currentTime = fraction * HelperUtils.sanitizedDuration(duration)
        setProgress(currentTime, animated: false)
    }

    private func setProgress(_ time: Double, animated: Bool) {
        if isDragging && animated { return }
        currentTime = HelperUtils.sanitizedDuration(time)
        updateLabels()

        let frame = trackFrame
        let fraction = duration > 0 ? min(1, max(0, currentTime / duration)) : 0
        let fillWidth = frame.width * fraction
        let thumbSize = thumbSize

        CATransaction.begin()
        CATransaction.setAnimationDuration(animated ? 0.2 : 0)
        trackLayer.frame = frame
        fillLayer.frame = CGRect(x: frame.minX, y: frame.minY, width: fillWidth, height: frame.height)
        thumbLayer.frame = CGRect(
            x: frame.minX + frame.width * fraction - thumbSize / 2,
            y: (bounds.height - thumbSize) / 2,
            width: thumbSize,
            height: thumbSize
        )
        trackLayer.cornerRadius = frame.height / 2
        fillLayer.cornerRadius = frame.height / 2
        thumbLayer.cornerRadius = thumbSize / 2
        CATransaction.commit()
        updateThumbVisibility()
    }

    // MARK: - Appearance

    private func updateLabels() {
        elapsedLabel.stringValue = HelperUtils.formattedDuration(currentTime)
        trailingLabel.stringValue = HelperUtils.formattedDuration(duration)
        trailingLabel.frame.origin.x = bounds.width - sideSlotWidth
    }

    private func updateLabelStyle() {
        let fontSize = (compact ? 10 : 11) * scale
        for label in [elapsedLabel, trailingLabel] {
            label.font = .monospacedDigitSystemFont(ofSize: fontSize, weight: .medium)
            label.textColor = neutral.withAlphaComponent(0.8)
        }
    }

    private func updateColors() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        trackLayer.backgroundColor = neutral.withAlphaComponent(compact ? 0.3 : 0.2).cgColor
        fillLayer.backgroundColor = accent.cgColor
        thumbLayer.backgroundColor = accent.cgColor
        CATransaction.commit()
    }

    private func updateThumbVisibility() {
        thumbLayer.isHidden = duration <= 0 || (!isDragging && !isHovering)
    }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        updateColors()
    }

    // MARK: - Accessibility

    override func isAccessibilityElement() -> Bool { duration > 0 }
    override func accessibilityRole() -> NSAccessibility.Role? { .slider }
    override func accessibilityLabel() -> String? { String(localized: "Playback position") }
    override func accessibilityMinValue() -> Any? { 0 }
    override func accessibilityMaxValue() -> Any? { duration }
    override func accessibilityValue() -> Any? { currentTime }

    func accessibilitySetValue(_ value: Any?) {
        guard let value = value as? NSNumber else { return }
        seekFromAccessibility(to: value.doubleValue)
    }

    override func accessibilityPerformIncrement() -> Bool {
        seekFromAccessibility(to: currentTime + 5)
    }

    override func accessibilityPerformDecrement() -> Bool {
        seekFromAccessibility(to: currentTime - 5)
    }

    @discardableResult
    private func seekFromAccessibility(to time: Double) -> Bool {
        guard duration > 0 else { return false }
        currentTime = min(duration, max(0, time))
        setProgress(currentTime, animated: false)
        playbackManager?.seekTo(time: currentTime)
        return true
    }
}
