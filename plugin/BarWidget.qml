import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "local.music"

  property string trackTitle: "Local Music"
  property string currentFolder: "~/phone"
  property int currentIndex: 1
  property int totalTracks: 0
  property bool isPlaying: false
  property bool isPaused: true
  property string loopMode: "all"
  property bool shuffleMode: false
  property int volumeLevel: 100
  property bool isMuted: false
  property string timePos: "00:00"
  property string timeDur: "00:00"
  property var trackList: []

  property bool popupOpen: false
  property bool wasChoosingFolder: false

  function close() {
    root.popupOpen = false
  }

  readonly property color foreground: bar ? bar.barForeground : Color.foreground
  implicitWidth: Math.max(Style.space(80), contentRow.implicitWidth + Style.space(16))
  implicitHeight: bar ? bar.barSize : Style.space(30)

  function applyStatusJson(data) {
    if (!data || data.error) return
    if (data.title && data.title !== root.trackTitle) {
      root.trackTitle = data.title
      scrollText.x = scrollClip.width
    }
    if (data.folder) root.currentFolder = data.folder
    if (data.current_index !== undefined) root.currentIndex = data.current_index
    if (data.total_tracks !== undefined) root.totalTracks = data.total_tracks
    if (data.is_playing !== undefined) root.isPlaying = data.is_playing
    if (data.is_paused !== undefined) root.isPaused = data.is_paused
    if (data.position_str) root.timePos = data.position_str
    if (data.duration_str) root.timeDur = data.duration_str
    if (data.loop_mode) root.loopMode = data.loop_mode
    if (data.shuffle !== undefined) root.shuffleMode = data.shuffle
    if (data.volume !== undefined) root.volumeLevel = data.volume
    if (data.is_muted !== undefined) root.isMuted = data.is_muted
  }

  function runCmd(action, arg) {
    if (action === "next") {
      if (root.trackList.length > 0) {
        var nextIdx = (root.currentIndex % root.trackList.length) + 1
        var item = root.trackList.find(function(t) { return t.index === nextIdx })
        if (item) {
          root.trackTitle = item.title
          scrollText.x = scrollClip.width
        }
        root.currentIndex = nextIdx
      }
      root.isPlaying = true
      root.isPaused = false
    } else if (action === "prev") {
      if (root.trackList.length > 0) {
        var prevIdx = root.currentIndex <= 1 ? root.trackList.length : root.currentIndex - 1
        var item2 = root.trackList.find(function(t) { return t.index === prevIdx })
        if (item2) {
          root.trackTitle = item2.title
          scrollText.x = scrollClip.width
        }
        root.currentIndex = prevIdx
      }
      root.isPlaying = true
      root.isPaused = false
    } else if (action === "toggle") {
      root.isPlaying = !root.isPlaying
      root.isPaused = !root.isPlaying
    } else if (action === "stop") {
      root.isPlaying = false
      root.isPaused = true
    } else if (action === "loop") {
      root.loopMode = root.loopMode === "all" ? "track" : (root.loopMode === "track" ? "off" : "all")
    }

    if (arg !== undefined) {
      cmdProcess.command = ["/home/heaven/.local/bin/omarchy-music-ipc", action, "" + arg]
    } else {
      cmdProcess.command = ["/home/heaven/.local/bin/omarchy-music-ipc", action]
    }
    cmdProcess.running = true
  }

  Timer {
    id: reopenTimer
    interval: 100
    repeat: false
    onTriggered: {
      root.popupOpen = true
      refreshList()
      refreshStatus()
    }
  }

  Process {
    id: cmdProcess
    running: false
    command: ["/home/heaven/.local/bin/omarchy-music-ipc", "status"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        try {
          var raw = text.trim()
          if (!raw) return
          var data = JSON.parse(raw)
          root.applyStatusJson(data)
          if (root.wasChoosingFolder) {
            root.wasChoosingFolder = false
            reopenTimer.restart()
          }
        } catch (e) {}
      }
    }
  }

  Process {
    id: statusProcess
    running: false
    command: ["/home/heaven/.local/bin/omarchy-music-ipc", "status"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        try {
          var raw = text.trim()
          if (!raw) return
          var data = JSON.parse(raw)
          root.applyStatusJson(data)
        } catch (e) {}
      }
    }
  }

  Process {
    id: listProcess
    running: false
    command: ["/home/heaven/.local/bin/omarchy-music-ipc", "list"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        try {
          var raw = text.trim()
          if (!raw) return
          var data = JSON.parse(raw)
          if (data.tracks) {
            var arr = []
            for (var i = 0; i < data.tracks.length; i++) {
              arr.push({ index: i + 1, title: data.tracks[i] })
            }
            root.trackList = arr
            root.totalTracks = arr.length
            if (data.current) root.currentIndex = data.current
            if (data.folder) root.currentFolder = data.folder
          }
        } catch (e) {}
      }
    }
  }

  function refreshStatus() {
    if (!statusProcess.running) {
      statusProcess.command = ["/home/heaven/.local/bin/omarchy-music-ipc", "status"]
      statusProcess.running = true
    }
  }

  function refreshList() {
    if (!listProcess.running) {
      listProcess.command = ["/home/heaven/.local/bin/omarchy-music-ipc", "list"]
      listProcess.running = true
    }
  }

  Timer {
    id: statusTimer
    interval: 150
    running: true
    repeat: true
    onTriggered: refreshStatus()
  }

  Component.onCompleted: {
    refreshStatus()
    refreshList()
  }

  Row {
    id: contentRow
    anchors.centerIn: parent
    spacing: Style.space(6)

    Text {
      id: playGlyph
      anchors.verticalCenter: parent.verticalCenter
      text: root.isPlaying ? "󰏤" : "󰐊"
      color: root.isPlaying ? (root.bar ? root.bar.barForeground : "#10b981") : Qt.darker(root.foreground, 1.4)
      font.family: root.bar ? root.bar.fontFamily : "Plus Jakarta Sans"
      font.pixelSize: Style.font.body
    }

    Item {
      id: scrollClip
      width: Style.space(130)
      height: playGlyph.height
      clip: true
      anchors.verticalCenter: parent.verticalCenter
      visible: root.trackTitle !== ""

      Text {
        id: scrollText
        text: root.trackTitle
        color: root.foreground
        font.family: root.bar ? root.bar.fontFamily : "Plus Jakarta Sans"
        font.pixelSize: Style.font.body
        anchors.verticalCenter: parent.verticalCenter

        Timer {
          id: marqueeTimer
          interval: 35
          running: !root.popupOpen && root.isPlaying
          repeat: true
          onTriggered: {
            scrollText.x -= 1
            if (scrollText.x < -scrollText.implicitWidth) {
              scrollText.x = scrollClip.width
            }
          }
        }
      }
    }

    Text {
      anchors.verticalCenter: parent.verticalCenter
      text: root.loopMode === "track" ? "🔂" : (root.loopMode === "all" ? "🔁" : "")
      color: "#06b6d4"
      font.pixelSize: 11
      visible: root.loopMode !== "off"
    }
  }

  MouseArea {
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton

    onClicked: function(mouse) {
      if (mouse.button === Qt.LeftButton) {
        root.popupOpen = !root.popupOpen
        if (root.popupOpen) refreshList()
      } else if (mouse.button === Qt.MiddleButton) {
        root.runCmd("next")
      } else if (mouse.button === Qt.RightButton) {
        root.runCmd("loop")
      }
    }

    // Scroll wheel adjusts independent music player volume
    onWheel: function(wheel) {
      if (wheel.angleDelta.y > 0) root.runCmd("volume_up")
      else if (wheel.angleDelta.y < 0) root.runCmd("volume_down")
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(320))
    contentHeight: popup.fittedContentHeight(Style.space(420))

    Column {
      id: mainCol
      width: parent.width
      spacing: Style.space(8)

      // Header
      Row {
        width: parent.width
        Text {
          text: "🎵 Local Music Player"
          color: root.bar ? root.bar.foreground : "#f8fafc"
          font.family: root.bar ? root.bar.fontFamily : "Plus Jakarta Sans"
          font.bold: true
          font.pixelSize: Style.font.body
        }
        Item { width: parent.width - 200; height: 1 }
        Text {
          text: root.loopMode === "all" ? "🔁 Loop All" : (root.loopMode === "track" ? "🔂 Loop 1" : "➡️ No Loop")
          color: "#06b6d4"
          font.pixelSize: Style.font.caption
          font.bold: true
        }
      }

      // Track card
      BorderSurface {
        width: parent.width
        height: Style.space(56)
        radius: Style.spacing.labelGap
        color: Style.normalFillFor(root.bar ? root.bar.foreground : Color.foreground, Color.accent)

        Column {
          anchors.fill: parent
          anchors.margins: Style.space(8)
          spacing: 2

          Text {
            text: root.trackTitle
            color: root.bar ? root.bar.foreground : "#f8fafc"
            font.bold: true
            font.pixelSize: Style.font.bodySmall
            width: parent.width
            elide: Text.ElideRight
          }
          Text {
            text: root.timePos + " / " + root.timeDur + "  •  Track " + root.currentIndex + " of " + root.totalTracks
            color: Qt.darker(root.bar ? root.bar.foreground : "#ffffff", 1.5)
            font.pixelSize: Style.font.caption
          }
        }
      }

      // Playback Controls (Prev, Play/Pause, Next, Stop)
      Row {
        width: parent.width
        spacing: Style.space(6)

        Button {
          width: (parent.width - Style.space(18)) / 4
          iconText: "󰒮"
          foreground: root.bar ? root.bar.foreground : Color.foreground
          onClicked: root.runCmd("prev")
        }

        Button {
          width: (parent.width - Style.space(18)) / 4
          iconText: root.isPlaying ? "󰏤" : "󰐊"
          foreground: root.bar ? root.bar.foreground : Color.foreground
          iconSize: Style.font.iconLarge
          onClicked: root.runCmd("toggle")
        }

        Button {
          width: (parent.width - Style.space(18)) / 4
          iconText: "󰒭"
          foreground: root.bar ? root.bar.foreground : Color.foreground
          onClicked: root.runCmd("next")
        }

        Button {
          width: (parent.width - Style.space(18)) / 4
          iconText: "󰓛"
          foreground: "#fca5a5"
          onClicked: root.runCmd("stop")
        }
      }

      // Dedicated Independent Music Volume Slider (Does not touch system volume)
      Row {
        width: parent.width
        spacing: Style.space(6)

        Button {
          width: Style.space(32)
          iconText: root.isMuted || root.volumeLevel === 0 ? "󰝟" : (root.volumeLevel < 50 ? "󰕿" : "󰕾")
          foreground: root.isMuted ? "#ef4444" : (root.bar ? root.bar.foreground : Color.foreground)
          onClicked: root.runCmd("mute")
        }

        Item {
          width: parent.width - Style.space(80)
          height: Style.space(28)

          Rectangle {
            anchors.centerIn: parent
            width: parent.width
            height: Style.space(6)
            radius: Style.space(3)
            color: Qt.rgba(255, 255, 255, 0.12)

            Rectangle {
              height: parent.height
              width: root.isMuted ? 0 : Math.max(0, Math.min(parent.width, (root.volumeLevel / 100) * parent.width))
              radius: Style.space(3)
              color: root.volumeLevel > 100 ? "#f59e0b" : "#6366f1"
            }
          }

          MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onPositionChanged: function(mouse) {
              if (pressed) {
                var pct = Math.max(0, Math.min(130, Math.round((mouse.x / width) * 100)))
                root.volumeLevel = pct
                root.isMuted = false
                root.runCmd("set_volume", pct)
              }
            }
            onClicked: function(mouse) {
              var pct = Math.max(0, Math.min(130, Math.round((mouse.x / width) * 100)))
              root.volumeLevel = pct
              root.isMuted = false
              root.runCmd("set_volume", pct)
            }
          }
        }

        Text {
          anchors.verticalCenter: parent.verticalCenter
          text: root.isMuted ? "Mute" : root.volumeLevel + "%"
          color: root.isMuted ? "#ef4444" : (root.bar ? root.bar.foreground : "#f8fafc")
          font.family: root.bar ? root.bar.fontFamily : "Plus Jakarta Sans"
          font.pixelSize: Style.font.caption
          font.bold: true
          width: Style.space(38)
          horizontalAlignment: Text.AlignRight
        }
      }

      // Loop, Shuffle, Select Folder
      Row {
        width: parent.width
        spacing: Style.space(6)

        Button {
          width: (parent.width - Style.space(12)) / 3
          text: root.loopMode === "all" ? "🔁 Loop" : (root.loopMode === "track" ? "🔂 1" : "➡️ Off")
          onClicked: root.runCmd("loop")
        }

        Button {
          width: (parent.width - Style.space(12)) / 3
          text: root.shuffleMode ? "🔀 Shuf" : "➡️ Seq"
          onClicked: root.runCmd("shuffle")
        }

        Button {
          width: (parent.width - Style.space(12)) / 3
          text: "📁 Folder..."
          onClicked: {
            root.wasChoosingFolder = true
            root.runCmd("choose_folder")
          }
        }
      }

      Text {
        text: "Playlist (" + root.totalTracks + " songs in " + root.currentFolder + "):"
        color: Qt.darker(root.bar ? root.bar.foreground : "#ffffff", 1.5)
        font.pixelSize: Style.font.caption
      }

      ListView {
        width: parent.width
        height: Style.space(150)
        clip: true
        model: root.trackList
        delegate: Rectangle {
          width: ListView.view.width
          height: Style.space(24)
          radius: Style.spacing.labelGap
          color: modelData.index === root.currentIndex ? Style.selectedFillFor(root.bar ? root.bar.foreground : Color.foreground, Color.accent) : (itemMouse.containsMouse ? Qt.rgba(255, 255, 255, 0.05) : "transparent")

          Row {
            anchors.fill: parent
            anchors.margins: 4
            spacing: 6
            Text {
              text: modelData.index === root.currentIndex ? "▶" : "" + modelData.index
              color: modelData.index === root.currentIndex ? "#10b981" : "#64748b"
              font.pixelSize: Style.font.caption
              font.bold: true
              width: Style.space(16)
            }
            Text {
              text: modelData.title
              color: root.bar ? root.bar.foreground : "#f8fafc"
              font.pixelSize: Style.font.caption
              width: parent.width - Style.space(24)
              elide: Text.ElideRight
            }
          }

          MouseArea {
            id: itemMouse
            anchors.fill: parent
            hoverEnabled: true
            onClicked: root.runCmd("play_index", modelData.index)
          }
        }
      }
    }
  }
}
