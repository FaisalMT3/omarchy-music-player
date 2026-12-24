import QtQuick
import qs.Commons
import qs.Ui

// The song playing. Click opens the window, right click pauses, middle click skips, scroll changes the volume.
// Dragging a link or a file onto it opens the window under the drag; dropping it here adds it to All songs.
BarWidget {
  id: root
  moduleName: "local.music"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property var s: engine.status
  readonly property color ink: bar ? bar.barForeground : Color.foreground

  Engine { id: engine; statusOnly: true }

  DropArea {
    anchors.fill: parent
    onEntered: function(e) {
      e.accepted = e.hasUrls || e.hasText
      if (e.accepted && root.bar && root.bar.shell) root.bar.shell.summon("local.music", '{"drag":true}')
    }
    onDropped: function(e) {
      e.accept(Qt.CopyAction)
      engine.send("drop", { urls: (e.hasUrls ? e.urls.map(String) : String(e.text).split(/\s+/)).filter(function(u) { return u.length > 0 }).slice(0, 200) })
      if (root.bar && root.bar.shell) root.bar.shell.summon("local.music", "{}")  // no drop to wait for any more
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    labelVisible: false
    hasVisualContent: true
    fixedWidth: root.vertical ? -1 : row.implicitWidth + Style.space(16)
    fixedHeight: root.vertical ? Style.bar.iconSlot : -1
    // The tooltip decides its own text format, so a title must not look like markup.
    tooltipText: (root.s.title ? root.s.title + (root.s.artist ? "\n" + root.s.artist : "") : "Music").replace(/</g, "‹")
    onPressed: function(b) {
      if (b === Qt.MiddleButton) engine.send("next")
      else if (b === Qt.RightButton) engine.send("toggle")
      else if (root.bar && root.bar.shell) root.bar.shell.toggle("local.music", "{}")
    }
    onWheelMoved: function(delta) { engine.send(delta > 0 ? "volume_up" : "volume_down") }

    Row {
      id: row
      anchors.centerIn: parent
      spacing: Style.space(6)
      opacity: root.s.is_playing ? 1 : 0.6

      Text {
        text: root.s.is_playing ? "󰎈" : "󰏤"
        color: root.ink
        font.family: root.bar ? root.bar.fontFamily : Style.font.family
        font.pixelSize: Style.font.body
        anchors.verticalCenter: parent.verticalCenter
      }
      Text {
        visible: !root.vertical
        width: Math.min(implicitWidth, Style.space(150))
        elide: Text.ElideRight
        textFormat: Text.PlainText
        text: root.s.title || "Music"
        color: root.ink
        font.family: root.bar ? root.bar.fontFamily : Style.font.family
        font.pixelSize: Style.font.body
        anchors.verticalCenter: parent.verticalCenter
      }
    }
  }
}
