import QtQuick
import Quickshell
import Quickshell.Io

// The connection to omarchy_music.py: one JSON object per line, pushed when something changes.
Item {
  id: root

  property bool active: true
  property bool statusOnly: false
  readonly property bool connected: socket.connected
  property var status: ({})
  property real statusAt: 0
  signal message(var m)

  function send(action, args) {
    if (!socket.connected) return
    socket.write(JSON.stringify(Object.assign({ action: action }, args || {})) + "\n")
    socket.flush()
  }

  Socket {
    id: socket
    path: Quickshell.env("XDG_RUNTIME_DIR") + "/omarchy-music.sock"
    connected: root.active
    onConnectedChanged: if (connected) root.send("watch", root.statusOnly ? { only: "status" } : {})
    parser: SplitParser {
      onRead: function(line) {
        var m
        try { m = JSON.parse(line) } catch (e) { return }
        if (m.type === "status") { root.status = m; root.statusAt = Date.now() }
        else root.message(m)
      }
    }
  }

  onActiveChanged: socket.connected = active
  Timer {
    interval: 2000
    repeat: true
    running: root.active && !socket.connected
    onTriggered: { socket.connected = false; socket.connected = true }
  }
}
