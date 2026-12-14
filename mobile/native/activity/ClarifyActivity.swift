import ActivityKit
import SwiftUI
import WidgetKit

@main
struct ClarifyActivity: Widget {
  private func presentation(_ context: ActivityViewContext<ClarifyActivityAttributes>) -> ActivityPresentation {
    ActivityPresentation(phase: context.isStale ? "stale" : context.state.phase,
      startedAt: context.state.startedAt, operationID: context.state.operationID)
  }

  var body: some WidgetConfiguration {
    ActivityConfiguration(for: ClarifyActivityAttributes.self) { context in
      presentation(context).lockScreen
        .activityBackgroundTint(.black)
        .activitySystemActionForegroundColor(.white)
        .widgetURL(URL(string: "clarify:///"))
    } dynamicIsland: { context in
      let display = presentation(context)
      return DynamicIsland {
        DynamicIslandExpandedRegion(.leading) { display.brand }
        DynamicIslandExpandedRegion(.trailing) { display.expandedTrailing }
        DynamicIslandExpandedRegion(.bottom) { display.expandedBottom }
      } compactLeading: {
        display.compactLeading
      } compactTrailing: {
        display.compactTrailing
      } minimal: {
        display.minimal
      }
      .widgetURL(URL(string: "clarify:///"))
      .keylineTint(display.tint)
    }
  }
}

// Presentation is independent of audio and transcript storage.
struct ActivityPresentation {
  let phase: String
  let startedAt: Date?
  let operationID: String?

  private var recording: Bool { phase == "recording" || phase == "locked" }
  private var title: String {
    switch phase {
    case "idle": return L("Microfone ativado")
    case "recording": return L("Gravando")
    case "locked": return L("Gravação travada")
    case "transcribing": return L("Transcrevendo…")
    case "rewriting": return L("Reescrevendo…")
    case "ready": return L("Texto pronto")
    case "error": return L("Confira o Clarify")
    default: return L("Abra o Clarify")
    }
  }

  var tint: Color {
    switch phase {
    case "recording", "locked": return Color(red: 1, green: 0.32, blue: 0.30)
    case "transcribing", "rewriting": return .cyan
    case "ready": return .mint
    case "idle": return .white
    default: return .orange
    }
  }

  private var symbol: String {
    switch phase {
    case "idle": return "mic.fill"
    case "recording": return "record.circle.fill"
    case "locked": return "lock.fill"
    case "transcribing": return "text.alignleft"
    case "rewriting": return "pencil.line"
    case "ready": return "checkmark.circle.fill"
    case "error": return "exclamationmark.triangle.fill"
    default: return "arrow.up.forward.app"
    }
  }

  var brand: some View {
    HStack(spacing: 5) {
      ClarifyMark().fill(recording ? tint : .white).frame(width: 18, height: 18)
      Text(L("Clarify")).font(.subheadline.weight(.medium)).lineLimit(1).minimumScaleFactor(0.75)
    }.foregroundStyle(.white.opacity(0.76)).accessibilityElement(children: .combine)
  }

  private var status: some View {
    Text(title).font(.headline).foregroundStyle(.white)
      .lineLimit(2).minimumScaleFactor(0.8).multilineTextAlignment(.leading)
  }

  private func elapsed(_ start: Date, size: CGFloat, width: CGFloat) -> some View {
    Text(timerInterval: start...start.addingTimeInterval(300), countsDown: false, showsHours: false)
      .font(.system(size: size, weight: .medium, design: .rounded)).monospacedDigit()
      .lineLimit(1).minimumScaleFactor(0.75).multilineTextAlignment(.trailing)
      .foregroundStyle(tint).frame(width: width, alignment: .trailing)
  }

  private func indicator(_ size: CGFloat) -> some View {
    Image(systemName: symbol).font(.system(size: size, weight: .semibold))
      .foregroundStyle(tint).accessibilityLabel(title)
  }

  @ViewBuilder private var finish: some View {
    if #available(iOS 17.0, *), recording, let operationID {
      Button(intent: FinishDictationIntent(operationID: operationID)) {
        RoundedRectangle(cornerRadius: 4, style: .continuous).fill(.white)
          .frame(width: 16, height: 16)
          .frame(width: 44, height: 44)
          .background(Color(red: 0.92, green: 0.18, blue: 0.17), in: Circle())
          .contentShape(Circle())
      }.buttonStyle(.plain).accessibilityLabel(L("Finalizar gravação"))
    }
  }

  var lockScreen: some View {
    HStack(spacing: 14) {
      VStack(alignment: .leading, spacing: 5) {
        brand
        status
      }
      Spacer(minLength: 0)
      if recording, let startedAt { elapsed(startedAt, size: 25, width: 66) }
      else { indicator(22).accessibilityHidden(true) }
      finish
    }.padding(.horizontal, 18).padding(.vertical, 16)
  }

  @ViewBuilder var expandedTrailing: some View {
    if recording, let startedAt { elapsed(startedAt, size: 18, width: 52) }
    else { indicator(16).accessibilityHidden(true) }
  }

  var expandedBottom: some View {
    HStack {
      status
      Spacer(minLength: 8)
      finish
    }.padding(.horizontal, 4).padding(.vertical, 4)
  }

  var compactLeading: some View {
    ClarifyMark().fill(recording ? tint : .white).frame(width: 19, height: 19)
      .accessibilityLabel(L("Clarify"))
  }

  @ViewBuilder var compactTrailing: some View {
    if recording, let startedAt {
      elapsed(startedAt, size: 14, width: 38).accessibilityLabel(title)
    } else { indicator(14) }
  }

  var minimal: some View { indicator(15) }
}
