import QtQuick 6.5

QtObject {
    // Keep these values aligned with compact black-and-white shell.
    readonly property color card: "#0c0c0d"
    readonly property color border: "#303034"
    readonly property color text: "#ffffff"
    readonly property color secondaryText: "#cccccc"
    readonly property color dim: subtleText
    readonly property color focusRing: "#6d9cff"
    readonly property color inset: "#141416"
    readonly property color control: "#1b1b1e"
    readonly property color controlHover: "#262629"
    readonly property color controlPressed: "#343439"
    readonly property color controlDisabled: "#101010"
    readonly property color subtleText: "#a3a3aa"

    property int fieldHeight: 36
    readonly property int fieldRadius: 8
    property int fieldFontSize: 13
    readonly property int panelWidth: 520
    readonly property int panelHeight: 430
    readonly property int fadeDuration: 180
    readonly property real uiScale: 1.1
}
