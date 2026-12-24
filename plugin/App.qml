import QtQuick
import QtQuick.Controls
import Quickshell
import qs.Commons

// The Music window. Songs, playlists, links and files are all moved by dragging; targetAt() decides where a drag lands.
Item {
  id: root

  property var shell: null
  property var manifest: null
  property var service: null
  property bool opened: false
  property bool closingFromHost: false

  property var lib: ({ tracks: [], playlists: [], bin: [] })
  property var jobs: []
  property string phone: ""
  property string note: ""
  property string view: ""          // playlist name, "" = all songs
  property bool binOpen: false
  property string search: ""
  property int cursor: -1
  property string renaming: ""
  property real now: Date.now()

  // What is being dragged: { kind: "song" | "bin" | "job" | "playlist" | "outside", key, title, artist, cover }
  property var drag: null
  property point dragPos: Qt.point(0, 0)
  property var target: null         // { kind: "list", index } | { kind: "playlist", name } | { kind: "all" | "new" | "bin" }

  readonly property var s: engine.status
  readonly property real position: Math.min(s.duration || 0, (s.position || 0) + (s.is_playing ? Math.max(0, now - engine.statusAt) / 1000 : 0))
  readonly property int rowHeight: Style.space(48)
  readonly property int sideWidth: Style.space(190)
  readonly property color dim: Util.alpha(Color.foreground, 0.58)
  readonly property color faint: Util.alpha(Color.foreground, 0.07)

  readonly property var byFile: {
    var m = {}
    lib.tracks.forEach(function(t) { m[t.file] = t })
    return m
  }
  readonly property var byRow: {
    var m = {}
    jobs.forEach(function(j) { m["job:" + j.id] = j })
    lib.bin.forEach(function(b) { m["bin:" + b.id] = b })
    return m
  }
  readonly property var viewFiles: {
    if (!view) return lib.tracks.map(function(t) { return t.file })
    var p = lib.playlists.find(function(p) { return p.name === root.view })
    return p ? p.files : []
  }
  readonly property var rows: {
    if (binOpen) return lib.bin.map(function(b) { return "bin:" + b.id })
    var q = search.toLowerCase()
    var out = viewFiles.filter(function(f) {
      var t = root.byFile[f]
      return t && (!q || (t.title + " " + t.artist).toLowerCase().indexOf(q) >= 0)
    }).map(function(f) { return "song:" + f })
    if (q) return out
    return out.concat(jobs.filter(function(j) { return !root.view || j.playlist === root.view }).map(function(j) { return "job:" + j.id }))
  }

  function info(key) {
    var i = key.indexOf(":")
    return (key.slice(0, i) === "song" ? byFile[key.slice(i + 1)] : byRow[key]) || ({ title: "", artist: "", cover: "", duration: 0 })
  }
  function kindOf(key) { return key.slice(0, key.indexOf(":")) }
  function idOf(key) { return key.slice(key.indexOf(":") + 1) }
  function clock(secs) {
    var n = Math.floor(secs || 0), r = n % 60, m = Math.floor(n / 60)
    return m >= 60 ? Math.floor(m / 60) + ":" + String(m % 60).padStart(2, "0") + ":" + String(r).padStart(2, "0") : m + ":" + String(r).padStart(2, "0")
  }
  function image(path) { return path ? "file://" + encodeURI(path) : "" }
  function show(name) { view = name; binOpen = false; search = ""; cursor = -1 }
  function say(text) { note = text; noteTimer.restart() }
  function playRow(key) {
    if (kindOf(key) === "song") engine.send("play", { file: idOf(key), queue: view })
    else if (kindOf(key) === "job" && info(key).state === "failed") engine.send("job", { id: idOf(key), retry: true })
  }
  function throwRow(key) {
    if (kindOf(key) === "song") engine.send("bin", { files: [idOf(key)], playlist: view })
    else if (kindOf(key) === "job") engine.send("job", { id: idOf(key) })
  }

  // ---- shell contract ----
  function open(payloadJson) {
    closingFromHost = false
    held = String(payloadJson).indexOf('"drag"') >= 0
    entered = false
    opened = true
    now = Date.now()
  }
  function close() { closingFromHost = true; opened = false; closingFromHost = false }
  function requestClose() {
    if (shell && typeof shell.hide === "function") shell.hide("local.music")
    else close()
  }

  Engine {
    id: engine
    active: root.opened
    onConnectedChanged: if (connected) send("phone")
    onMessage: function(m) {
      if (m.type === "library") {
        root.lib = m
        if (root.view && !m.playlists.some(function(p) { return p.name === root.view })) root.view = ""
      } else if (m.type === "jobs") root.jobs = m.jobs
      else if (m.type === "phone") root.phone = m.text
      else if (m.type === "note") root.say(m.text)
      else if (m.type === "result" && m.created) root.renaming = m.created  // stay in the open list: more songs may follow
      else if (m.type === "result" && m.renamed && root.renamedOpen) root.show(m.renamed)
    }
  }
  property bool renamedOpen: false  // the list being renamed is the one on screen

  Timer { id: noteTimer; interval: 5000; onTriggered: root.note = "" }
  Timer { interval: 500; repeat: true; running: root.opened && !!root.s.is_playing; onTriggered: root.now = Date.now() }
  Timer { interval: 15000; repeat: true; running: root.opened; onTriggered: engine.send("phone") }

  // Closes once another window has the focus. The focus follows the mouse here, so the pointer gets time to
  // travel from the bar, and a window opened under a drag waits for the drop.
  property bool held: false
  property bool entered: false
  Timer {
    interval: root.held ? 20000 : root.entered ? 400 : 2000
    running: root.opened && !stage.Window.active && !root.drag
    onTriggered: root.requestClose()
  }

  // ---- dragging ----
  function within(item, x, y) {
    if (!item || !item.visible) return false
    var p = item.mapFromItem(stage, x, y)
    return p.x >= 0 && p.y >= 0 && p.x < item.width && p.y < item.height
  }
  function targetAt(x, y) {
    var kind = drag ? drag.kind : ""
    var adds = kind === "song" || kind === "bin" || kind === "outside"
    if (within(foot, x, y)) return kind === "song" || kind === "job" || kind === "playlist" ? { kind: "bin" } : null
    if (!adds) return null
    if (within(allRow, x, y)) return kind === "song" ? null : { kind: "all" }
    for (var i = 0; i < names.count; i++)
      if (within(names.itemAt(i), x, y)) return { kind: "playlist", name: names.itemAt(i).modelData }
    if (within(newRow, x, y)) return kind === "bin" ? null : { kind: "new" }
    if (!within(list, x, y)) return null
    if (binOpen || !view || search) return kind === "outside" ? { kind: "all" } : null
    var at = Math.round((list.mapFromItem(stage, x, y).y + list.contentY - list.originY) / rowHeight)
    return { kind: "list", index: Math.max(0, Math.min(at, viewFiles.length)) }
  }
  function moveDrag(x, y) { dragPos = Qt.point(x, y); target = targetAt(x, y) }
  function beginDrag(key, x, y) {
    drag = Object.assign({}, info(key), { kind: kindOf(key), key: idOf(key) })
    moveDrag(x, y)
  }
  function endDrag(drop, urls) {
    var d = drag, t = target
    drag = null
    target = null
    if (!drop || !d || !t) return
    var name = t.kind === "list" ? view : t.kind === "playlist" ? t.name : ""
    var index = t.kind === "list" ? t.index : null
    if (t.kind === "bin") {
      if (d.kind === "playlist") engine.send("bin_playlist", { playlist: d.key })
      else throwRow(d.kind + ":" + d.key)
    } else if (d.kind === "outside") {
      engine.send("drop", { urls: urls, playlist: name, index: index, new: t.kind === "new" })
    } else if (d.kind === "bin") {
      engine.send("restore", { id: d.key, playlist: name, index: index })
    } else if (t.kind === "new") {
      engine.send("new_playlist", { files: [d.key] })
    } else {
      var p = lib.playlists.find(function(p) { return p.name === name })
      if (t.kind === "playlist" && p.files.indexOf(d.key) >= 0) say("Already in " + name)
      else {
        engine.send("place", { playlist: name, files: [d.key], index: index })
        if (t.kind === "playlist") say("Added to " + name)
      }
    }
  }
  function dropText(text) {
    var urls = String(text || "").split(/\s+/).filter(function(u) { return u.length > 0 })
    if (urls.length) engine.send("drop", { urls: urls.slice(0, 200), playlist: binOpen ? "" : view })
  }

  component T: Text {
    textFormat: Text.PlainText
    color: Color.foreground
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    elide: Text.ElideRight
  }

  // Turns a press into a click or a drag; the pointer is reported in window coordinates.
  component Grip: MouseArea {
    id: grip
    property string key: ""
    property bool draggable: true
    property point from
    property bool dragging: false
    signal tapped()
    hoverEnabled: true
    preventStealing: true
    cursorShape: Qt.PointingHandCursor
    onPressed: function(e) { from = Qt.point(e.x, e.y); dragging = false; stage.forceActiveFocus() }
    onPositionChanged: function(e) {
      if (!pressed || !draggable) return
      var p = mapToItem(stage, e.x, e.y)
      if (dragging) root.moveDrag(p.x, p.y)
      else if (Math.abs(e.x - from.x) + Math.abs(e.y - from.y) > Style.space(8)) { dragging = true; root.beginDrag(key, p.x, p.y) }
    }
    onReleased: { if (dragging) root.endDrag(true); else tapped(); dragging = false }
    onCanceled: { if (dragging) root.endDrag(false); dragging = false }
  }

  component Word: T {
    id: word
    property bool on: true
    signal tapped()
    color: on ? Color.foreground : root.dim
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: tapped()
    MouseArea {
      anchors { fill: parent; margins: -Style.space(6) }
      cursorShape: Qt.PointingHandCursor
      onClicked: word.tapped()
    }
  }

  component SideRow: Item {
    id: side
    property string label: ""
    property string count: ""
    property bool on: false
    property bool aimed: false
    property string key: ""         // set when the row itself can be dragged
    signal tapped()
    signal doubleTapped()
    width: root.sideWidth
    height: Style.space(29)
    Accessible.role: Accessible.Button
    Accessible.name: label + " " + count
    Accessible.onPressAction: tapped()
    Rectangle { anchors.fill: parent; color: side.aimed ? Util.alpha(Color.accent, 0.35) : sideGrip.containsMouse && !root.drag ? root.faint : "transparent" }
    T {
      anchors { left: parent.left; right: number.left; leftMargin: Style.space(18); rightMargin: Style.space(8); verticalCenter: parent.verticalCenter }
      text: side.label
      visible: root.renaming === "" || root.renaming !== side.label
      font.bold: side.on
      color: side.on || side.aimed ? Color.foreground : Util.alpha(Color.foreground, 0.78)
    }
    T { id: number; anchors { right: parent.right; rightMargin: Style.space(16); verticalCenter: parent.verticalCenter } text: side.count; color: root.dim }
    Grip { id: sideGrip; anchors.fill: parent; key: side.key; draggable: key !== ""; onTapped: side.tapped(); onDoubleClicked: side.doubleTapped() }
  }

  FloatingWindow {
    id: window
    visible: root.opened
    title: "Music"
    color: Color.background
    implicitWidth: Style.space(860)
    implicitHeight: Style.space(560)
    minimumSize: Qt.size(Style.space(520), Style.space(400))
    onVisibleChanged: if (!visible && root.opened && !root.closingFromHost) root.requestClose()

    DropArea {
      id: stage
      anchors.fill: parent
      focus: true
      HoverHandler { onHoveredChanged: if (hovered) { root.entered = true; root.held = false } }

      onEntered: function(e) {
        e.accepted = e.hasUrls || e.hasText
        if (!e.accepted) return
        root.drag = { kind: "outside", key: "", title: "" }
        root.moveDrag(e.x, e.y)
      }
      onPositionChanged: function(e) { if (root.drag) root.moveDrag(e.x, e.y) }
      onExited: root.endDrag(false)
      onDropped: function(e) {
        var urls = e.hasUrls ? e.urls.map(String) : String(e.text).split(/\s+/)
        e.accept(Qt.CopyAction)
        root.moveDrag(e.x, e.y)
        root.held = root.entered = false
        root.endDrag(true, urls.filter(function(u) { return u.length > 0 }).slice(0, 200))
      }

      Keys.onPressed: function(e) {
        var key = root.rows[root.cursor]
        var ctrl = e.modifiers & Qt.ControlModifier
        e.accepted = true
        if (e.key === Qt.Key_Escape) {
          if (root.drag) root.endDrag(false)
          else if (root.search) root.search = ""
          else root.requestClose()
        } else if (ctrl && e.key === Qt.Key_Z) engine.send("undo")
        else if (ctrl && e.key === Qt.Key_V) root.dropText(Quickshell.clipboardText)
        else if (e.key === Qt.Key_Up || e.key === Qt.Key_Down) {
          var by = e.key === Qt.Key_Up ? -1 : 1
          if ((e.modifiers & Qt.AltModifier) && key && root.view && !root.search && root.kindOf(key) === "song") {
            var to = root.cursor + by
            if (to < 0 || to >= root.viewFiles.length) return
            engine.send("place", { playlist: root.view, files: [root.idOf(key)], index: by > 0 ? to + 1 : to })
          }
          root.cursor = Math.max(0, Math.min(root.rows.length - 1, root.cursor + by))
          list.positionViewAtIndex(root.cursor, ListView.Contain)
        } else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) {
          if (key || root.search) root.playRow(key || root.rows[0] || "song:")
        } else if (e.key === Qt.Key_Delete) { if (key) root.throwRow(key) }
        else if (e.key === Qt.Key_Backspace) root.search = root.search.slice(0, -1)
        else if (e.key === Qt.Key_Space && !root.search) engine.send("toggle")
        else if (!ctrl && e.text && e.text >= " " && !root.binOpen) { root.search += e.text; root.cursor = 0 }
        else e.accepted = false
      }

      // ---------------- left: cover, playlists, bin
      Item {
        id: side
        width: root.sideWidth
        anchors { left: parent.left; top: parent.top; bottom: bar.top }

        Image {
          id: cover
          width: parent.width
          height: status === Image.Ready && side.height > Style.space(400) ? width : 0
          visible: height > 0
          source: root.image(root.s.cover)
          sourceSize: Qt.size(400, 400)
          fillMode: Image.PreserveAspectCrop
          asynchronous: true
          retainWhileLoading: true
          MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: engine.send("toggle") }
          WheelHandler { onWheel: function(e) { engine.send(e.angleDelta.y > 0 ? "volume_up" : "volume_down") } }
        }

        Flickable {
          id: shelf
          anchors { left: parent.left; right: parent.right; top: cover.bottom; bottom: foot.top; topMargin: Style.space(12) }
          contentHeight: Math.max(height, shelfColumn.implicitHeight)
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          interactive: !root.drag

          Column {
            id: shelfColumn
            width: parent.width
            SideRow {
              id: allRow
              label: "All songs"
              count: root.lib.tracks.length
              on: !root.view && !root.binOpen
              aimed: !!root.target && root.target.kind === "all"
              onTapped: root.show("")
            }
            Repeater {
              id: names
              model: ScriptModel { values: root.lib.playlists.map(function(p) { return p.name }) }
              SideRow {
                id: nameRow
                required property string modelData
                readonly property var list: root.lib.playlists.find(function(p) { return p.name === modelData }) || ({ files: [] })
                label: modelData
                count: list.files.length
                on: root.view === modelData && !root.binOpen
                aimed: !!root.target && root.target.kind === "playlist" && root.target.name === modelData
                opacity: root.drag && root.drag.kind === "playlist" && root.drag.key === modelData ? 0.35 : 1
                key: "playlist:" + modelData
                onDoubleTapped: root.renaming = modelData
                onTapped: root.show(modelData)

                Loader {
                  active: root.renaming === nameRow.modelData
                  anchors { fill: parent; leftMargin: Style.space(18); rightMargin: Style.space(40) }
                  sourceComponent: TextInput {
                    text: nameRow.modelData
                    color: Color.foreground
                    selectionColor: Color.accent
                    selectedTextColor: Color.background
                    font.family: Style.font.family
                    font.pixelSize: Style.font.body
                    font.bold: true
                    verticalAlignment: TextInput.AlignVCenter
                    clip: true
                    maximumLength: 80
                    Component.onCompleted: { forceActiveFocus(); selectAll() }
                    Keys.onEscapePressed: { root.renaming = ""; stage.forceActiveFocus() }
                    onEditingFinished: {
                      if (root.renaming !== nameRow.modelData) return
                      root.renaming = ""
                      if (text.trim() && text !== nameRow.modelData) {
                        root.renamedOpen = root.view === nameRow.modelData
                        engine.send("rename", { playlist: nameRow.modelData, name: text })
                      }
                      stage.forceActiveFocus()
                    }
                  }
                }
              }
            }
            Item {
              id: newRow
              width: parent.width
              height: Math.max(Style.space(34), shelf.height - y)
              Rectangle { anchors.fill: parent; color: root.target && root.target.kind === "new" ? Util.alpha(Color.accent, 0.35) : "transparent" }
              T {
                x: Style.space(18)
                y: Style.space(7)
                text: "drop for new playlist"
                font.pixelSize: Style.font.bodySmall
                color: Util.alpha(Color.foreground, root.drag ? 0.8 : 0.42)
              }
            }
          }
        }

        Column {
          id: foot
          width: parent.width
          anchors { bottom: parent.bottom; bottomMargin: Style.space(12) }
          SideRow {
            id: binRow
            label: "Bin"
            count: root.lib.bin.length || ""
            on: root.binOpen
            aimed: !!root.target && root.target.kind === "bin"
            onTapped: { root.show(""); root.binOpen = true }
          }
          T {
            x: Style.space(18)
            width: parent.width - Style.space(30)
            text: !engine.connected ? "Music engine is not running" : root.note || root.phone || " "
            font.pixelSize: Style.font.bodySmall
            color: root.note ? Color.foreground : root.dim
            wrapMode: Text.Wrap
            maximumLineCount: 2
          }
        }
      }

      // ---------------- right: the songs
      T {
        id: heading
        anchors { left: side.right; leftMargin: Style.space(24); top: parent.top; topMargin: Style.space(14) }
        height: visible ? Style.space(28) : 0
        visible: !!root.search || (root.binOpen && root.lib.bin.length > 0)
        color: root.search ? Color.foreground : root.dim
        text: root.search ? root.search + "▏" : "Drag a song back to All songs or a playlist"
      }

      ListView {
        id: list
        anchors { left: side.right; right: parent.right; top: heading.bottom; bottom: bar.top; leftMargin: Style.space(12); rightMargin: Style.space(12) }
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: !root.drag
        bottomMargin: Style.space(10)
        model: ScriptModel { values: root.rows }
        ScrollBar.vertical: ScrollBar { policy: list.contentHeight > list.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
        displaced: Transition { NumberAnimation { property: "y"; duration: Style.duration(150); easing.type: Easing.OutCubic } }
        move: Transition { NumberAnimation { property: "y"; duration: Style.duration(150); easing.type: Easing.OutCubic } }

        delegate: Item {
          id: row
          required property string modelData
          required property int index
          readonly property var t: root.info(modelData)
          readonly property bool job: root.kindOf(modelData) === "job"
          readonly property bool failed: job && t.state === "failed"
          readonly property bool current: !root.binOpen && !job && root.idOf(modelData) === root.s.file
          width: list.width
          height: root.rowHeight
          opacity: root.drag && root.drag.kind + ":" + root.drag.key === modelData ? 0.3 : 1
          Accessible.role: Accessible.ListItem
          Accessible.name: t.title + " " + (t.artist || "")
          Accessible.onPressAction: root.playRow(modelData)

          Rectangle {
            anchors.fill: parent
            radius: Math.min(Style.cornerRadius, Style.space(6))
            color: (rowGrip.containsMouse && !root.drag) || root.cursor === row.index ? root.faint : "transparent"
          }
          Rectangle {
            id: thumb
            x: Style.space(10)
            width: Style.space(36)
            height: width
            anchors.verticalCenter: parent.verticalCenter
            color: root.faint
            Image {
              anchors.fill: parent
              source: root.image(row.t.cover)
              sourceSize: Qt.size(72, 72)
              fillMode: Image.PreserveAspectCrop
              asynchronous: true
            }
          }
          Column {
            anchors { left: thumb.right; right: time.left; leftMargin: Style.space(12); rightMargin: Style.space(12); verticalCenter: parent.verticalCenter }
            T { width: parent.width; text: row.t.title; font.bold: row.current; color: row.current ? Color.accent : row.job ? root.dim : Color.foreground }
            T {
              width: parent.width
              visible: text !== ""
              font.pixelSize: Style.font.bodySmall
              color: row.failed ? Color.urgent : root.dim
              text: !row.job ? row.t.artist || "" : row.failed ? row.t.error + ". Click to try again" : row.t.state === "downloading" ? "Downloading" : row.t.state === "reading" ? "One moment" : "Waiting"
            }
          }
          T {
            id: time
            anchors { right: parent.right; rightMargin: Style.space(12); verticalCenter: parent.verticalCenter }
            color: root.dim
            font.pixelSize: Style.font.bodySmall
            text: !row.job ? (row.t.duration ? root.clock(row.t.duration) : "") : row.t.state === "downloading" ? Math.round(row.t.progress * 100) + "%" : ""
          }
          Rectangle {
            visible: row.job && row.t.state === "downloading"
            anchors { left: thumb.right; leftMargin: Style.space(12); bottom: parent.bottom }
            width: (time.x - x - Style.space(12)) * (row.t.progress || 0)
            height: Style.space(1)
            color: Color.accent
          }
          Grip { id: rowGrip; anchors.fill: parent; key: row.modelData; onTapped: { root.cursor = row.index; root.playRow(row.modelData) } }
        }

        Rectangle {
          visible: !!root.target && root.target.kind === "list"
          x: Style.space(10)
          y: (root.target ? root.target.index || 0 : 0) * root.rowHeight - list.contentY + list.originY - 1
          width: parent.width - Style.space(20)
          height: 2
          color: Color.accent
        }
        Timer {  // scroll while a drag is held at an edge
          interval: 16
          repeat: true
          running: !!root.target && root.target.kind === "list"
          onTriggered: {
            var y = list.mapFromItem(stage, root.dragPos.x, root.dragPos.y).y, edge = Style.space(36)
            var by = y < edge ? -6 : y > list.height - edge ? 6 : 0
            var most = Math.max(0, list.contentHeight - list.height)
            if (!by || !most) return
            list.contentY = list.originY + Math.max(0, Math.min(most, list.contentY - list.originY + by))
            root.moveDrag(root.dragPos.x, root.dragPos.y)
          }
        }
      }
      T {
        anchors.centerIn: list
        visible: root.rows.length === 0 && engine.connected
        color: root.dim
        text: root.binOpen ? "The bin is empty" : root.search ? "No song matches" : root.view ? "Drag songs here" : "Drop a YouTube link or audio files here"
      }

      // ---------------- bottom: the song playing
      Item {
        id: bar
        height: Style.space(60)
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        WheelHandler { onWheel: function(e) { engine.send(e.angleDelta.y > 0 ? "volume_up" : "volume_down") } }

        Rectangle { width: parent.width; height: Style.space(2); color: Util.alpha(Color.foreground, 0.14) }
        Rectangle {
          readonly property real at: seek.pressed ? Math.max(0, Math.min(1, seek.mouseX / seek.width)) : root.s.duration ? root.position / root.s.duration : 0
          width: parent.width * at
          height: seek.containsMouse || seek.pressed ? Style.space(4) : Style.space(2)
          color: Color.accent
        }
        T {
          anchors { left: parent.left; leftMargin: Style.space(18); right: words.left; rightMargin: Style.space(20); top: parent.top; topMargin: Style.space(14) }
          id: nowTitle
          text: root.s.title || ""
          font.bold: true
        }
        T { anchors { left: nowTitle.left; right: nowTitle.right; top: nowTitle.bottom } text: root.s.artist || ""; font.pixelSize: Style.font.bodySmall; color: root.dim }
        MouseArea {
          anchors { left: parent.left; right: words.left; top: parent.top; bottom: parent.bottom; rightMargin: Style.space(12) }
          cursorShape: Qt.PointingHandCursor
          Accessible.role: Accessible.Button
          Accessible.name: root.s.is_playing ? "Pause" : "Play"
          Accessible.onPressAction: engine.send("toggle")
          onClicked: engine.send("toggle")
        }
        Row {
          id: words
          anchors { right: parent.right; rightMargin: Style.space(24); verticalCenter: parent.verticalCenter; verticalCenterOffset: Style.space(1) }
          spacing: Style.space(20)
          T { visible: !!root.s.title && !root.s.is_playing; text: "paused"; color: Color.accent }
          Word { text: root.s.loop_mode === "track" ? "repeat one" : root.s.loop_mode === "off" ? "repeat off" : "repeat all"; on: root.s.loop_mode !== "off"; onTapped: engine.send("loop") }
          Word { text: "shuffle"; on: !!root.s.shuffle; onTapped: engine.send("shuffle") }
          Word { text: root.s.is_muted ? "muted" : (root.s.volume || 0) + "%"; on: false; onTapped: engine.send("mute") }
          T { visible: !!root.s.title; text: root.clock(root.position) + " / " + root.clock(root.s.duration); color: root.dim }
        }
        MouseArea {
          id: seek
          width: parent.width
          height: Style.space(12)
          y: -Style.space(4)
          hoverEnabled: true
          preventStealing: true
          cursorShape: Qt.PointingHandCursor
          onReleased: engine.send("seek", { position: Math.max(0, Math.min(1, mouseX / width)) * (root.s.duration || 0) })
        }
      }

      // ---------------- the thing being dragged
      Rectangle {
        visible: !!root.drag && root.drag.kind !== "outside"
        x: root.dragPos.x + Style.space(12)
        y: root.dragPos.y - height / 2
        width: Math.min(Style.space(280), ghostText.implicitWidth + Style.space(root.drag && root.drag.cover ? 68 : 28))
        height: Style.space(44)
        radius: Math.min(Style.cornerRadius, Style.space(6))
        color: Qt.tint(Color.background, Util.alpha(Color.foreground, 0.12))
        Image {
          id: ghostCover
          x: Style.space(6)
          width: visible ? Style.space(32) : 0
          height: Style.space(32)
          visible: !!root.drag && !!root.drag.cover
          anchors.verticalCenter: parent.verticalCenter
          source: root.drag ? root.image(root.drag.cover) : ""
          sourceSize: Qt.size(72, 72)
        }
        T {
          id: ghostText
          anchors { left: ghostCover.right; leftMargin: Style.space(10); right: parent.right; rightMargin: Style.space(12); verticalCenter: parent.verticalCenter }
          text: root.drag ? root.drag.title || root.drag.key || "" : ""
        }
      }
    }
  }
}
