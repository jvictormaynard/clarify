import QtQuick 6.5
import QtQuick.Controls 6.5
import QtQuick.Dialogs 6.5
import QtQuick.Layouts 6.5
import QtQuick.Window 6.5

ApplicationWindow {
    id: root
    objectName: "audioFilesWindow"
    property bool presentationVisible: false
    readonly property Theme visualTheme: theme
    width: theme.panelWidth * theme.uiScale
    height: theme.panelHeight * theme.uiScale
    minimumWidth: 400
    minimumHeight: 300
    visible: presentationVisible
    title: qsTr("Import audio")
    color: theme.card
    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    onClosing: function(close) { close.accepted = false; if (!audioBatch.running) workflow.closeFiles() }
    readonly property bool compact: height < 400 || width < 480
    Theme { id: theme; fieldHeight: root.compact ? 32 : 36 }
    Item {
        id: filesPage
        anchors.fill: parent
        objectName: "filesPage"

        // File imports are an explicit batch route.  Start with the
        // saved transcription route, but keep every picker change
        // local to this batch instead of mutating Settings.
        property var persistedTranscriptionRoute:
            settings.routes["transcription"]
        property string batchExecution:
            persistedTranscriptionRoute.providerId === "local_asr"
            ? "local" : "cloud"
        property string batchProviderId:
            persistedTranscriptionRoute.providerId || ""
        property string batchModelId:
            persistedTranscriptionRoute.modelId || ""
        property bool batchRouteTouched: false
        property bool manualBatchModel: false
        readonly property var defaultAudioModels: ({
            "gemini": "gemini-2.5-flash",
            "openai": "whisper-1",
            "groq": "whisper-large-v3-turbo",
            "local_asr": "ggml-small"
        })

        function providerIdsForExecution(execution) {
            var providers = settings.providersForScope("transcription")
            var selected = []
            for (var index = 0; index < providers.length; ++index) {
                var providerId = providers[index]
                if ((execution === "local" && providerId === "local_asr")
                        || (execution === "cloud" && providerId !== "local_asr"))
                    selected.push(providerId)
            }
            return selected
        }

        function modelIdsForProvider(providerId) {
            var models = []
            var addModel = function(model) {
                var value = String(model || "").trim()
                if (value !== "" && models.indexOf(value) < 0)
                    models.push(value)
            }
            var route = persistedTranscriptionRoute
            if (route && route.providerId === providerId)
                addModel(route.modelId)
            var state = settings.providerStates[providerId]
            if (state && state.models) {
                for (var index = 0; index < state.models.length; ++index)
                    addModel(state.models[index])
            }
            addModel(defaultAudioModels[providerId])
            return models
        }

        function defaultModelForProvider(providerId) {
            var route = persistedTranscriptionRoute
            if (route && route.providerId === providerId && route.modelId)
                return route.modelId
            var models = modelIdsForProvider(providerId)
            return models.length > 0 ? models[0] : ""
        }

        function initializeBatchRoute() {
            manualBatchModel = false
            var route = persistedTranscriptionRoute
            var providerId = route && route.providerId
                    ? route.providerId : ""
            var execution = providerId === "local_asr" ? "local" : "cloud"
            var providers = providerIdsForExecution(execution)
            if (providers.indexOf(providerId) < 0)
                providerId = providers.length > 0 ? providers[0] : ""
            batchExecution = execution
            batchProviderId = providerId
            batchModelId = route && route.providerId === providerId
                    ? route.modelId : defaultModelForProvider(providerId)
            batchRouteTouched = false
        }

        function selectBatchExecution(execution) {
            manualBatchModel = false
            var providers = providerIdsForExecution(execution)
            var providerId = providers.indexOf(batchProviderId) >= 0
                    ? batchProviderId
                    : (providers.length > 0 ? providers[0] : "")
            batchExecution = execution
            batchProviderId = providerId
            batchModelId = defaultModelForProvider(providerId)
            batchRouteTouched = true
        }

        function selectBatchProvider(providerId) {
            if (providerIdsForExecution(batchExecution).indexOf(providerId) < 0)
                return
            batchProviderId = providerId
            manualBatchModel = false
            batchModelId = defaultModelForProvider(providerId)
            batchRouteTouched = true
        }

        function selectBatchModel(model) {
            batchModelId = String(model || "").trim()
            batchRouteTouched = true
        }

        function commitBatchModel() {
            var value = batchModelId
            if (manualBatchModel)
                value = batchModelField.text
            batchModelId = String(value || "").trim()
            batchRouteTouched = true
        }

        function startBatch() {
            commitBatchModel()
            audioBatch.start(
                audioBatch.selectedFiles,
                batchProviderId,
                batchModelId,
                workflow.language,
                workflow.mode
            )
        }

        function retryBatch() {
            commitBatchModel()
            audioBatch.retryFailed(
                batchProviderId,
                batchModelId,
                workflow.language,
                workflow.mode
            )
        }

        Component.onCompleted: initializeBatchRoute()

        Connections {
            target: settings

            function onConfigChanged() {
                if (!filesPage.batchRouteTouched && !audioBatch.running)
                    filesPage.initializeBatchRoute()
            }
        }

        FileDialog {
            id: audioFileDialog
            title: qsTr("Import audio files")
            fileMode: FileDialog.OpenFiles
            nameFilters: [
                qsTr("Audio files") + " (*.wav *.aif *.aiff *.au *.flac *.oga *.ogg *.wv)",
                qsTr("All files") + " (*)"
            ]
            onAccepted: {
                var paths = []
                for (var index = 0; index < selectedFiles.length; ++index)
                    paths.push(selectedFiles[index].toLocalFile())
                audioBatch.setSelectedFiles(paths)
            }
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: root.compact ? 12 : 22
            spacing: root.compact ? 8 : 16

            RowLayout {
                Layout.fillWidth: true

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4

                    Label {
                        Layout.fillWidth: true
                        text: qsTr("Import audio")
                        color: theme.text
                        font.pixelSize: root.compact ? 18 : 23
                        font.weight: Font.DemiBold
                        font.letterSpacing: -0.5
                    }

                    Label {
                        Layout.fillWidth: true
                        text: audioBatch.running
                              ? qsTr("Transcribing selected files")
                              : filesPage.batchExecution === "local" ? qsTr("Audio stays on this computer")
                              : qsTr("Audio goes to %1").arg(settings.providerName(filesPage.batchProviderId))
                        wrapMode: Text.WordWrap
                        color: theme.dim
                        font.pixelSize: 12
                    }
                }

                AppButton {
                    iconSource: "icons/x.svg"
                    theme: root.visualTheme
                    quiet: true
                    enabled: !audioBatch.running
                    Layout.preferredWidth: 32
                    Layout.preferredHeight: 32
                    Accessible.name: qsTr("Close audio import")
                    onClicked: workflow.closeFiles()
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 4
                columnSpacing: root.compact ? 8 : 12
                rowSpacing: root.compact ? 6 : 10

                Label {
                    text: qsTr("Route")
                    color: theme.dim
                    font.pixelSize: 12
                }

                SearchSelect {
                    id: batchExecutionBox
                    objectName: "batchExecutionBox"
                    visualTheme: theme
                    Layout.fillWidth: true
                    enabled: !audioBatch.running
                    caption: qsTr("Transcription route")
                    searchable: false
                    options: [{id: "local", label: qsTr("Local Whisper")}, {id: "cloud", label: qsTr("Cloud")}]
                    value: filesPage.batchExecution
                    onActivated: function(value) { filesPage.selectBatchExecution(value) }
                }

                Label {
                    text: qsTr("Provider")
                    color: theme.dim
                    font.pixelSize: 12
                }

                SearchSelect {
                    id: batchProviderBox
                    objectName: "batchProviderBox"
                    visualTheme: theme
                    Layout.fillWidth: true
                    enabled: !audioBatch.running
                    caption: qsTr("Transcription service")
                    searchable: false
                    options: filesPage.providerIdsForExecution(filesPage.batchExecution).map(function(id) { return {id: id, label: settings.providerName(id)} })
                    value: filesPage.batchProviderId
                    onActivated: function(value) { filesPage.selectBatchProvider(value) }
                }

                Label {
                    text: qsTr("Model")
                    color: theme.dim
                    font.pixelSize: 12
                }

                SearchSelect {
                    id: batchModelBox
                    objectName: "batchModelBox"
                    visualTheme: theme
                    Layout.fillWidth: true
                    enabled: !audioBatch.running
                    Layout.columnSpan: 3
                    caption: qsTr("Transcription model")
                    searchPlaceholder: qsTr("Search models")
                    options: filesPage.modelIdsForProvider(filesPage.batchProviderId).map(function(id) { return {id: id, label: id} })
                    value: filesPage.batchModelId
                    secondaryActionText: filesPage.batchExecution === "cloud" ? qsTr("Use model ID…") : ""
                    onSecondaryRequested: {
                        filesPage.manualBatchModel = true
                        Qt.callLater(function() { batchModelField.forceActiveFocus(); batchModelField.selectAll() })
                    }
                    onActivated: function(value) { filesPage.manualBatchModel = false; filesPage.selectBatchModel(value) }
                }

                Label {
                    visible: filesPage.manualBatchModel
                    text: qsTr("Model ID")
                    color: theme.dim
                    font.pixelSize: 12
                }
                SettingsField {
                    id: batchModelField
                    objectName: "batchModelField"
                    visualTheme: theme
                    visible: filesPage.manualBatchModel
                    enabled: !audioBatch.running
                    Layout.columnSpan: 3
                    Layout.fillWidth: true
                    text: filesPage.batchModelId
                    placeholderText: qsTr("For models not listed by your service")
                    Accessible.name: qsTr("Custom transcription model ID")
                    onEditingFinished: filesPage.selectBatchModel(text)
                }
            }

            Rectangle {
                radius: 12
                color: theme.inset
                border.color: theme.border
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true

                ScrollView {
                    id: batchScroll
                    contentWidth: availableWidth
                    anchors.fill: parent
                    anchors.margins: root.compact ? 6 : 12
                    clip: true

                    Column {
                        width: batchScroll.availableWidth
                        spacing: 4

                        Repeater {
                            model: fileResults.rows.length ? [] : audioBatch.selectedFiles
                            delegate: RowLayout {
                                required property int index
                                required property string modelData
                                readonly property string fileName: modelData.split(/[\\/]/).pop()
                                width: parent.width
                                Label {
                                    Layout.fillWidth: true
                                    text: parent.fileName
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 13
                                    elide: Text.ElideMiddle
                                }
                                AppButton {
                                    text: qsTr("Remove")
                                    Accessible.name: qsTr("Remove %1").arg(parent.fileName)
                                    theme: root.visualTheme
                                    enabled: !audioBatch.running
                                    quiet: true
                                    Layout.preferredWidth: 74
                                    Layout.preferredHeight: 28
                                    onClicked: {
                                        let paths = audioBatch.selectedFiles.slice()
                                        paths.splice(parent.index, 1)
                                        audioBatch.setSelectedFiles(paths)
                                    }
                                }
                            }
                        }

                        Repeater {
                            id: fileResults
                            // File order stays fixed through progress and retries. Keep the
                            // delegates (and text selection) when only the results change.
                            readonly property var rows: audioBatch.results
                            model: rows.length

                            delegate: Rectangle {
                                id: fileResultRow
                                required property int index
                                readonly property var result: fileResults.rows[index]
                                readonly property bool hasTranscript: result.status === "succeeded"
                                                                      && result.text.length > 0
                                readonly property string transcriptPath: hasTranscript ? result.path : ""
                                property bool copying: false
                                readonly property string copyLabel: copying ? "Copying…"
                                        : transcriptCopyResetTimer.running ? qsTr("Copied") : qsTr("Copy")
                                onTranscriptPathChanged: {
                                    transcriptText.deselect()
                                    transcriptCopyResetTimer.stop()
                                    copying = false
                                }
                                width: parent.width
                                height: hasTranscript ? 182 : 54
                                radius: 7
                                color: "transparent"

                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    height: 1
                                    color: theme.border
                                }

                                Timer {
                                    id: transcriptCopyResetTimer
                                    interval: 900
                                    repeat: false
                                }

                                Connections {
                                    target: audioBatch
                                    enabled: fileResultRow.copying

                                    function onCopyCompleted(path, success) {
                                        if (path !== fileResultRow.transcriptPath)
                                            return
                                        fileResultRow.copying = false
                                        if (success)
                                            transcriptCopyResetTimer.restart()
                                    }
                                }

                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 8
                                    anchors.rightMargin: 8
                                    anchors.topMargin: 4
                                    anchors.bottomMargin: 4
                                    spacing: 3

                                    Label {
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: 22
                                        text: fileResultRow.result.name
                                        color: theme.text
                                        font.pixelSize: 12
                                        elide: Text.ElideMiddle
                                    }

                                    Label {
                                        text: qsTr(fileResultRow.result.status)
                                        color: fileResultRow.result.status === "failed"
                                               ? theme.secondaryText : theme.dim
                                        font.pixelSize: 12
                                    }

                                    ScrollView {
                                        property bool fadeShown: fileResultRow.hasTranscript
                                        visible: fadeShown || opacity > 0.001
                                        opacity: fadeShown ? 1.0 : 0.0
                                        Behavior on opacity {
                                            NumberAnimation {
                                                duration: theme.fadeDuration
                                                easing.type: Easing.OutCubic
                                            }
                                        }
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: 88
                                        clip: true

                                        SettingsArea {
                                            id: transcriptText
                                            visualTheme: theme
                                            flat: true
                                            width: parent.width
                                            height: Math.max(implicitHeight, 88)
                                            text: fileResultRow.result.text
                                            readOnly: true
                                            color: theme.secondaryText
                                            font.pixelSize: 12
                                            Accessible.name: qsTr("Transcript for ")
                                                              + fileResultRow.result.name
                                        }
                                    }

                                    RowLayout {
                                        property bool fadeShown: fileResultRow.hasTranscript
                                        visible: fadeShown || opacity > 0.001
                                        opacity: fadeShown ? 1.0 : 0.0
                                        Behavior on opacity {
                                            NumberAnimation {
                                                duration: theme.fadeDuration
                                                easing.type: Easing.OutCubic
                                            }
                                        }
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: 32
                                        spacing: 5

                                        Label {
                                            text: qsTr("Select text to reuse")
                                            color: theme.dim
                                            font.pixelSize: 12
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }

                                        AppButton {
                                            text: fileResultRow.copyLabel
                                            theme: root.visualTheme
                                            enabled: !audioBatch.running
                                            Layout.preferredWidth: 74
                                            Layout.preferredHeight: 30
                                            Accessible.name: qsTr("Copy transcript for ")
                                                              + fileResultRow.result.name
                                            onClicked: {
                                                if (fileResultRow.copying)
                                                    return
                                                transcriptCopyResetTimer.stop()
                                                fileResultRow.copying = true
                                                if (!audioBatch.copyFile(fileResultRow.transcriptPath))
                                                    fileResultRow.copying = false
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Label {
                            visible: !audioBatch.selectedFiles.length && !fileResults.rows.length
                            width: parent.width
                            height: batchScroll.availableHeight
                            text: qsTr("No files selected")
                            color: theme.dim
                            font.pixelSize: theme.fieldFontSize
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                property bool fadeShown: audioBatch.lastError !== ""
                visible: fadeShown || opacity > 0.001
                opacity: fadeShown ? 1.0 : 0.0
                Behavior on opacity {
                    NumberAnimation {
                        duration: theme.fadeDuration
                        easing.type: Easing.OutCubic
                    }
                }
                text: qsTr(audioBatch.lastError)
                color: theme.secondaryText
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 5

                AppButton {
                    text: qsTr("Choose files")
                    theme: root.visualTheme
                    visible: !audioBatch.running
                    primary: !audioBatch.selectedFiles.length
                    Layout.preferredWidth: root.compact ? 112 : 124
                    Accessible.name: qsTr("Choose local audio files")
                    onClicked: audioFileDialog.open()
                }
                Item { Layout.fillWidth: true }

                AppButton {
                    text: qsTr("Cancel")
                    theme: root.visualTheme
                    quiet: true
                    visible: audioBatch.running
                    enabled: audioBatch.running
                    Layout.preferredWidth: 74
                    Layout.preferredHeight: 32
                    Accessible.name: qsTr("Cancel audio transcription")
                    onClicked: audioBatch.cancel()
                }

                AppButton {
                    text: qsTr("Retry")
                    theme: root.visualTheme
                    quiet: true
                    visible: !audioBatch.running && audioBatch.canRetry
                    enabled: visible
                    Layout.preferredWidth: 52
                    Layout.preferredHeight: 32
                    Accessible.name: qsTr("Retry failed audio files")
                    onClicked: filesPage.retryBatch()
                }

                AppButton {
                    text: audioBatch.selectedFiles.length === 1 ? qsTr("Transcribe 1 file")
                          : audioBatch.selectedFiles.length ? qsTr("Transcribe %1 files").arg(audioBatch.selectedFiles.length)
                          : qsTr("Transcribe")
                    visible: !audioBatch.running
                    primary: enabled
                    theme: root.visualTheme
                    enabled: !audioBatch.running
                             && audioBatch.selectedFiles.length > 0
                    Layout.preferredWidth: 148
                    Accessible.name: text
                    onClicked: filesPage.startBatch()
                }

            }
        }
    }

}
