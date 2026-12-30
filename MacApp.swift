// Native home and menu bar. The same CLI owns project selection and all record changes.
import AppKit
import LocalAuthentication

let files = FileManager.default
let home = URL(fileURLWithPath: ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory(), isDirectory: true)
let shared = home.appendingPathComponent(".local/share", isDirectory: true)
let resources = Bundle.main.resourceURL!.appendingPathComponent("TrailHistory", isDirectory: true)
let python = resources.appendingPathComponent("python/bin/python3.13")
let appVersion = Bundle.main.infoDictionary?["TrailHistoryVersion"] as? String ?? ""
let appBuild = Bundle.main.infoDictionary?["TrailHistoryBuild"] as? Int ?? 1
let checking = CommandLine.arguments.dropFirst().first == "--check-ui"
let accent = NSColor(srgbRed:0.16,green:0.32,blue:0.66,alpha:1)
let ink = NSColor(name:nil) { style in
    style.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua ?
        NSColor(srgbRed:0.94,green:0.96,blue:1,alpha:1) : NSColor(srgbRed:0.09,green:0.15,blue:0.26,alpha:1)
}
let secondary = NSColor(name:nil) { style in
    style.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua ?
        NSColor(srgbRed:0.69,green:0.75,blue:0.84,alpha:1) : NSColor(srgbRed:0.31,green:0.38,blue:0.50,alpha:1)
}
final class Surface: NSView {
    override func draw(_ dirtyRect: NSRect) {
        let dark = effectiveAppearance.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua
        (dark ? NSColor(srgbRed:0.085,green:0.113,blue:0.17,alpha:1) :
                NSColor(srgbRed:0.94,green:0.96,blue:0.985,alpha:1)).setFill()
        dirtyRect.fill()
    }
}
final class Banner: NSView {
    override func draw(_ dirtyRect: NSRect) {
        let base = NSColor(srgbRed:0.096,green:0.13,blue:0.25,alpha:1)
        let edge = NSColor(srgbRed:0.155,green:0.24,blue:0.425,alpha:1)
        NSGradient(starting:base,ending:edge)!.draw(in:bounds,angle:4)
        let origin = floor(bounds.width*0.54)
        let block: CGFloat = 6
        for (dx,y,w,h) in [(-9,0,4,3),(-6,3,2,1),(-4,4,5,1),(1,3,1,1),(2,2,6,1),(8,3,1,1),(9,4,1,6),(8,10,1,1),(3,11,5,1),(2,12,1,1),(1,13,1,6)] {
            NSColor.white.withAlphaComponent(0.065).setFill()
            NSRect(x:origin+CGFloat(dx)*block,y:CGFloat(y)*block,width:CGFloat(w)*block,height:CGFloat(h)*block).fill()
        }
        NSColor.systemMint.withAlphaComponent(0.2).setFill()
        NSRect(x:origin+7*block,y:9*block,width:3*block,height:3*block).fill()
    }
}
let tint = NSColor(name: nil) { appearance in
    appearance.bestMatch(from:[.aqua, .darkAqua]) == .darkAqua ? .systemMint :
        NSColor(srgbRed:0.02,green:0.45,blue:0.37,alpha:1)
}
let caution = NSColor(name:nil) { appearance in
    appearance.bestMatch(from:[.aqua, .darkAqua]) == .darkAqua ? .systemOrange :
        NSColor(srgbRed:0.65,green:0.32,blue:0.02,alpha:1)
}

// An existing custom installation can opt in with a single store name. Never discover other folders.
func selectedStore() -> URL? {
    let setting = shared.appendingPathComponent("trail-history-desktop-store")
    let name = files.fileExists(atPath: setting.path) ? smallText(setting) : "trail-history"
    guard let name, name.range(of: "^[a-z][a-z0-9_-]{0,62}$", options: .regularExpression) != nil else { return nil }
    let folder = shared.appendingPathComponent(name, isDirectory: true)
    if files.fileExists(atPath:folder.path) && !directPath(folder) { return nil }
    if name != "trail-history" && !files.fileExists(atPath: folder.appendingPathComponent("settings.json").path) { return nil }
    return folder
}

struct ClientSummary: Decodable {
    let id, title: String
    let received: Double?
}

struct FileProtectionInfo: Decodable {
    let watching, unread: Int
    let issue: Bool
    var alert: Bool { issue || unread > 0 }
}

struct DiscussionBackupInfo: Decodable {
    let state: String
    var due: Bool
    let nextDue: TimeInterval?
    let waiting: Int?
    let issue: String?
    var needsCheck: Bool { state == "error" || !(issue ?? "").isEmpty }
    mutating func updateDue(at now: TimeInterval) -> Bool {
        guard let nextDue, due != (now >= nextDue) else { return false }
        due = now >= nextDue
        return true
    }
}

// SQLite uses a rollback journal. A committed write changes the database file itself.
struct BackupStamp: Equatable {
    let inode: ino_t
    let seconds, nanos: Int
    init?(_ file: URL) {
        var st=stat()
        guard directPath(file),lstat(file.path,&st)==0,st.st_nlink==1 else { return nil }
        inode=st.st_ino
        seconds=st.st_ctimespec.tv_sec
        nanos=st.st_ctimespec.tv_nsec
    }
    func changedSince(_ start: TimeInterval) -> Bool {
        TimeInterval(seconds)+TimeInterval(nanos)/1e9 >= start
    }
}

struct Project: Decodable {
    var discussionBackup: DiscussionBackupInfo?
    let protection: FileProtectionInfo?
    let traceReview: Bool?
    let name, root, state: String
    let files: Int
    let sync: Bool
    let hooks: [String]
    let optionalClients: [String]?
    let clientEvents: [String: Double]?
    let clientSummary: [ClientSummary]?
    let lastChange: Double?
    let associated: Bool?
    let captureBlocked, rootUnavailable, storageBlocked: Bool?
    let isolated: Int?
    let promptRecording: Bool?
    let displayTitle, displayCode: String?
    var title: String { displayTitle ?? URL(fileURLWithPath: root).lastPathComponent }
    var reminderEligible:Bool { !paused && state != "archived" && rootUnavailable != true }
    var paused: Bool { state == "paused" }
    var storagePaused: Bool { state == "attention" && storageBlocked == true }
    var valid: Bool {
        name.range(of: "^[a-z][a-z0-9_-]{0,31}$", options: .regularExpression) != nil && root.hasPrefix("/")
    }
}

final class Click: NSButton {
    var run: (() -> Void)?
    var primary = false
    override func draw(_ dirtyRect:NSRect) {
        if !primary { super.draw(dirtyRect); return }
        (isHighlighted ? accent.blended(withFraction:0.25,of:.black)! : accent).setFill()
        NSBezierPath(roundedRect:bounds,xRadius:8,yRadius:8).fill()
        let attributes:[NSAttributedString.Key:Any] = [.font:font!, .foregroundColor:NSColor.white]
        let text = NSAttributedString(string:title,attributes:attributes)
        let size = text.size()
        let x = floor((bounds.width-size.width-21)/2)
        if let icon = image?.copy() as? NSImage {
            icon.isTemplate = true
            let target = NSRect(x:x,y:floor((bounds.height-15)/2),width:15,height:15)
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current?.cgContext.beginTransparencyLayer(auxiliaryInfo:nil)
            icon.draw(in:target,from:.zero,operation:.sourceOver,fraction:1,respectFlipped:true,hints:nil)
            NSColor.white.setFill()
            target.fill(using:.sourceAtop)
            NSGraphicsContext.current?.cgContext.endTransparencyLayer()
            NSGraphicsContext.restoreGraphicsState()
        }
        text.draw(at:NSPoint(x:x+21,y:floor((bounds.height-size.height)/2)))
    }
    override var intrinsicContentSize: NSSize {
        guard primary,let font else { return super.intrinsicContentSize }
        let text = (title as NSString).size(withAttributes:[.font:font])
        return NSSize(width:ceil(text.width)+51,height:34)
    }
    init(_ title: String, symbol: String? = nil, primary: Bool = false, _ handler: @escaping () -> Void) {
        super.init(frame: .zero)
        self.title = title
        self.target = self
        self.action = #selector(performAction)
        self.run = handler
        bezelStyle = .rounded
        controlSize = .large
        font = .systemFont(ofSize: 13, weight: primary ? .semibold : .regular)
        if let symbol {
            image = NSImage(systemSymbolName: symbol, accessibilityDescription: title)
            imagePosition = .imageLeading
            imageHugsTitle = true
        }
        if primary {
            self.primary = true
            isBordered = false
            focusRingType = .exterior
            invalidateIntrinsicContentSize()
        }
        setContentHuggingPriority(.required, for: .horizontal)
    }
    required init?(coder: NSCoder) { fatalError() }
    @objc func performAction() { run?() }
}

func label(_ text: String, _ size: CGFloat = 13, _ weight: NSFont.Weight = .regular,
           _ color: NSColor = .labelColor) -> NSTextField {
    let field = NSTextField(labelWithString: text)
    field.font = .systemFont(ofSize: size, weight: weight)
    field.textColor = color
    field.lineBreakMode = .byTruncatingMiddle
    field.maximumNumberOfLines = 1
    field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    return field
}
func stack(_ views: [NSView], vertical: Bool = false, spacing: CGFloat = 10) -> NSStackView {
    let view = NSStackView(views: views)
    view.orientation = vertical ? .vertical : .horizontal
    view.alignment = vertical ? .leading : .centerY
    view.spacing = spacing
    view.detachesHiddenViews = false
    return view
}
func spacer() -> NSView {
    let v = NSView()
    v.setContentHuggingPriority(.defaultLow, for: .horizontal)
    return v
}

final class Trail: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    let store = selectedStore()
    var language = "zh"
    var window: NSWindow!
    private var status: NSStatusItem?
    private let statusMenu=NSMenu()
    private let routeIcon=NSImage(contentsOf:resources.deletingLastPathComponent().appendingPathComponent("Route.png"))
    private weak var reminderMenu:NSMenuItem?
    private weak var reminderButton:NSButton?
    private var modelAlerts:ModelAlerts?
    private var backupControls=[Int:(button:Click,stamp:BackupStamp?)]()
    private var backupReadStarted: TimeInterval = 0
    private var readingBackups = false
    private var queuedTargets=[ModelTarget]()
    var projects = [Project]()
    var timelines = [String:HistoryWindow]()
    var panels = [String:Process]()
    var busy = false
    var issue = false
    var installed = false
    var refreshTime = Date.distantPast
    var pendingRefresh = false
    var pendingChanges = [Project]()
    var scroll: NSScrollView?
    func t(_ zh: String, _ en: String, _ traditional: String) -> String {
        language == "en" ? en : language == "zh-Hant" ? traditional : zh
    }
    var openTitle: String { t("打开 TrailHistory","Open TrailHistory","打開 TrailHistory") }
    var manageTitle: String { t("管理项目…","Manage projects…","管理專案…") }
    var timelineTitle: String { t("打开时间线","Open timeline","打開時間軸") }
    var backupsTitle: String { t("对话备份…","Backups…","對話備份…") }
    var recoveryTitle: String { t("打开加密备份…","Open encrypted backup…","開啟加密備份…") }
    func backupTitle(_ info: DiscussionBackupInfo) -> String {
        if info.needsCheck { return t("检查对话备份…","Check backups…","檢查對話備份…") }
        if info.due { return t("清洗提醒","Review due","清理提醒")+" · "+String(info.waiting ?? 0) }
        return backupsTitle
    }
    var tracesTitle: String { t("上传轨迹…","Upload traces…","上傳軌跡…") }
    var quitTitle: String { t("退出界面，保留后台留档","Quit interface, keep recording","結束介面，保留背景留檔") }
    var protectedTitle: String { t("重点文件保护…","Protected files…","重點檔案保護…") }
    func state(_ project: Project) -> String {
        if let info = project.protection, info.alert {
            if info.issue { return t("请检查文件保护","Check file protection","請檢查檔案保護") }
            return t("重点文件提醒 ","File alerts ","重點檔案提醒 ") + String(info.unread)
        }
        if project.rootUnavailable == true { return t("原项目目录不可用","Original folder unavailable","原專案目錄無法使用") }
        if project.storagePaused { return t("本地存储达上限","Local storage limit reached","本機儲存達上限") }
        if project.captureBlocked == true && project.state == "attention" {
            if let n = project.isolated, n > 0 {
                return t("部分留档 · 已隔离 \(n) 个文件","Partial capture · \(n) isolated","部分留檔 · 已隔離 \(n) 個檔案")
            }
            return t("源码留档被拦截","Source capture blocked","原始碼留檔遭攔截")
        }
        switch project.state {
        case "running": return t("留档中","Recording","留檔中")
        case "offline": return t("后台未响应","Recorder offline","背景未回應")
        case "paused": return t("已暂停","Paused","已暫停")
        case "archived": return t("已归档","Archived","已封存")
        default: return t("需要检查","Check status","需要檢查")
        }
    }
    func toggleTitle(_ project: Project) -> String {
        project.paused ? t("继续留档","Resume","繼續留檔") : t("暂停留档","Pause","暫停留檔")
    }
    func applicationDidFinishLaunching(_ note: Notification) {
        language = smallText(shared.appendingPathComponent("trail-history-language")) ?? "zh"
        let style: NSWindow.StyleMask = [.titled,.closable,.miniaturizable,.resizable,.fullSizeContentView]
        window = NSWindow(contentRect: NSRect(x:0,y:0,width:748,height:482),styleMask:style,backing:.buffered,defer:false)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.title = "TrailHistory"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.minSize = NSSize(width: 630,height: 378)
        if checking && CommandLine.arguments.contains("--compact") { window.setContentSize(window.minSize) }
        window.backgroundColor = NSColor(srgbRed:0.10,green:0.14,blue:0.27,alpha:1)
        if checking,let preview = ProcessInfo.processInfo.environment["TRAIL_THEME"] {
            NSApp.appearance = NSAppearance(named:preview=="light" ? .aqua : .darkAqua)
        }
        window.center()
        routeIcon?.size = NSSize(width:19,height:19)
        routeIcon?.accessibilityDescription = "TrailHistory"
        routeIcon?.isTemplate = true
        statusMenu.delegate=self
        // Hiding even a temporary status item persists in the user's AppKit defaults.
        if !checking {
            let item=NSStatusBar.system.statusItem(withLength:NSStatusItem.squareLength)
            item.autosaveName="TrailHistoryMain"
            // A new name inherits the unnamed item's hidden state until it has
            // its own value. Repair this once, then respect later user choices.
            let defaults=UserDefaults.standard
            if !defaults.bool(forKey:"namedStatusItemConfigured") {
                if !item.isVisible {item.isVisible=true}
                defaults.set(true,forKey:"namedStatusItemConfigured")
            }
            item.button?.image=routeIcon
            item.button?.toolTip="TrailHistory"
            item.menu=statusMenu
            status=item
            modelAlerts=ModelAlerts(self)
            Timer.scheduledTimer(withTimeInterval:60,repeats:true) { [weak self] _ in
                guard let self,self.window.occlusionState.contains(.visible) else { return }
                self.checkBackups()
            }.tolerance = 5
            NSWorkspace.shared.notificationCenter.addObserver(self,selector:#selector(wake),name:NSWorkspace.didWakeNotification,object:nil)
        }
        buildMenus()
        refresh()
        if !checking && !CommandLine.arguments.contains("--menu-only") { show() }
    }
    @objc private func wake() { modelAlerts?.refresh(poll:true) }
    func applicationDidBecomeActive(_ notification: Notification) {
        modelAlerts?.refresh()
        if window != nil && !checking && window.isVisible && !busy && Date().timeIntervalSince(refreshTime)>2 { refresh() }
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if window != nil { show() }
        return true
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if let child = panels.values.first(where:{ $0.isRunning }) {
            NSRunningApplication(processIdentifier:child.processIdentifier)?.activate(options:[.activateIgnoringOtherApps])
            alert(t("请先关闭项目管理窗口，避免中断当前操作。","Close the manager first so its current operation can finish.","請先關閉專案管理視窗，避免中斷操作。"))
            return .terminateCancel
        }
        return .terminateNow
    }
    func alert(_ message: String) {
        NSApp.activate(ignoringOtherApps:true)
        let a = NSAlert()
        a.messageText = "TrailHistory"
        a.informativeText = message
        a.runModal()
    }
    @objc func show() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        if !busy && Date().timeIntervalSince(refreshTime)>2 { refresh() }
    }
    @objc func backupsFromMenu(_ item: NSMenuItem) {
        if let project = item.representedObject as? Project { openManager(project.name, panel:.backups) }
    }
    @objc func recover() { openManager("",panel:.recover) }
    private func recoveryButton() -> Click {
        Click(recoveryTitle,symbol:"lock.doc") { [weak self] in self?.recover() }
    }
    @objc func manage() { openManager("default") }
    @objc func quit() { NSApp.terminate(nil) }
    @objc func reload() {
        if let timeline = timelines.values.first(where:{ $0.window.isKeyWindow }) { timeline.reload() }
        else { refresh() }
    }
    @objc func findInGraph() {
        timelines.values.first(where:{ $0.window.isKeyWindow })?.focusSearch()
    }
    @objc func openFromMenu(_ item: NSMenuItem) {
        if let project = item.representedObject as? Project { openTimeline(project) }
    }
    @objc func protectedFromMenu(_ item: NSMenuItem) {
        if let project = item.representedObject as? Project { openManager(project.name, panel:.protected) }
    }
    @objc func tracesFromMenu(_ item: NSMenuItem) {
        if let project = item.representedObject as? Project { openManager(project.name, panel:.traces) }
    }
    @objc func toggleFromMenu(_ item: NSMenuItem) {
        if let project = item.representedObject as? Project { toggle(project) }
    }
    func item(_ name: String, _ action: Selector?, key: String = "", project: Project? = nil) -> NSMenuItem {
        let result = NSMenuItem(title:name,action:action,keyEquivalent:key)
        result.target = self
        result.representedObject = project
        return result
    }
    private var reminderTitle:String {
        modelAlerts?.caption ?? t("缺型号时通知我","Notify me of missing models","缺型號時通知我")
    }
    @objc private func configureReminders() {modelAlerts?.configure()}
    @objc private func restoreIcon() {
        status?.isVisible=true
        if status?.isVisible != true {
            alert(t("请在系统设置 → 菜单栏中允许 TrailHistory。","Allow TrailHistory in System Settings → Menu Bar.","請在系統設定 → 選單列中允許 TrailHistory。"))
        }
    }
    func updateReminderControls() {
        let caption=reminderTitle
        reminderMenu?.isHidden = !installed
        if reminderMenu?.title != caption+"…" {reminderMenu?.title=caption+"…"}
        let state=modelAlerts?.state ?? .off
        if reminderMenu?.state != state {reminderMenu?.state=state}
        if let button=reminderButton,button.title != caption {
            button.title=caption
            button.toolTip=caption
            button.setAccessibilityLabel(caption)
        }
    }
    func discardPendingReminders() {
        queuedTargets.removeAll()
        for timeline in timelines.values {timeline.discardPendingReminders()}
    }
    func buildMenus() {
        let main = NSMenu()
        let app = NSMenu()
        let top = NSMenuItem()
        main.addItem(top)
        top.submenu = app
        app.addItem(withTitle:t("关于 TrailHistory","About TrailHistory","關於 TrailHistory"),
                    action:#selector(NSApplication.orderFrontStandardAboutPanel(_:)),keyEquivalent:"")
        app.addItem(.separator())
        app.addItem(item(openTitle,#selector(show),key:"1"))
        app.addItem(item(manageTitle,#selector(manage),key:","))
        app.addItem(item(recoveryTitle,#selector(recover)))
        let reminders=item(reminderTitle+"…",#selector(configureReminders))
        app.addItem(reminders)
        reminderMenu=reminders
        app.addItem(item(t("显示菜单栏图标","Show Menu Bar Icon","顯示選單列圖示"),#selector(restoreIcon)))
        app.addItem(item(t("刷新","Refresh","重新整理"),#selector(reload),key:"r"))
        app.addItem(.separator())
        app.addItem(withTitle:t("隐藏 TrailHistory","Hide TrailHistory","隱藏 TrailHistory"),
                    action:#selector(NSApplication.hide(_:)),keyEquivalent:"h")
        app.addItem(item(quitTitle,#selector(quit),key:"q"))
        let edit = NSMenu(title:t("编辑","Edit","編輯"))
        main.addItem(withTitle:edit.title,action:nil,keyEquivalent:"").submenu = edit
        edit.addItem(withTitle:t("剪切","Cut","剪下"),action:#selector(NSText.cut(_:)),keyEquivalent:"x")
        edit.addItem(withTitle:t("复制","Copy","拷貝"),action:#selector(NSText.copy(_:)),keyEquivalent:"c")
        edit.addItem(withTitle:t("粘贴","Paste","貼上"),action:#selector(NSText.paste(_:)),keyEquivalent:"v")
        edit.addItem(withTitle:t("全选","Select All","全選"),action:#selector(NSText.selectAll(_:)),keyEquivalent:"a")
        edit.addItem(.separator())
        edit.addItem(item(t("查找版本","Find version","尋找版本"),#selector(findInGraph),key:"f"))
        let windows = NSMenu(title:t("窗口","Window","視窗"))
        main.addItem(withTitle:windows.title,action:nil,keyEquivalent:"").submenu = windows
        windows.addItem(withTitle:t("关闭窗口","Close Window","關閉視窗"),
                        action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        windows.addItem(withTitle:t("最小化","Minimize","最小化"),
                        action:#selector(NSWindow.performMiniaturize(_:)),keyEquivalent:"m")
        NSApp.windowsMenu = windows
        NSApp.mainMenu = main
        populate(statusMenu)
    }
    func menuNeedsUpdate(_ menu: NSMenu) {
        populate(menu)
        // Refresh cached state on demand only. Never poll a project or client log from the UI.
        if !checking && !busy && Date().timeIntervalSince(refreshTime)>5 { refresh() }
    }
    func populate(_ menu: NSMenu) {
        menu.removeAllItems()
        menu.addItem(item(openTitle,#selector(show)))
        menu.addItem(.separator())
        for project in projects where project.state != "archived" {
            let parent = item(project.title+"   ·   "+state(project),nil)
            let actions = NSMenu()
            actions.addItem(item(timelineTitle,#selector(openFromMenu(_:)),project:project))
            if let info = project.discussionBackup {
                actions.addItem(item(backupTitle(info),#selector(backupsFromMenu(_:)),project:project))
            }
            if project.traceReview == true {
                actions.addItem(item(tracesTitle,#selector(tracesFromMenu(_:)),project:project))
            }
            if project.protection != nil {
                actions.addItem(item(protectedTitle,#selector(protectedFromMenu(_:)),project:project))
            }
            actions.addItem(item(toggleTitle(project),#selector(toggleFromMenu(_:)),project:project))
            parent.submenu = actions
            menu.addItem(parent)
        }
        if !projects.isEmpty { menu.addItem(.separator()) }
        if installed {
            let reminder=item(reminderTitle+"…",#selector(configureReminders))
            reminder.state=modelAlerts?.state ?? .off
            menu.addItem(reminder)
        }
        if store != nil { menu.addItem(item(manageTitle,#selector(manage))) }
        menu.addItem(item(recoveryTitle,#selector(recover)))
        menu.addItem(item(quitTitle,#selector(quit)))
    }
    enum Panel: String { case settings="", protected="--protected", traces="--traces", backups="--backups", discussion="--discussion", recover="--recover" }
    func openManager(_ name: String, panel: Panel = .settings, step:String?=nil, reveal:((String)->Void)?=nil) {
        var arguments = ["-IB",resources.appendingPathComponent("launcher.py").path]
        if panel == .recover {
            // Recovery uses the app's own reader, even if the local installation is unavailable.
            arguments.append(panel.rawValue)
        } else {
            guard let store else { return }
            arguments += ["--mac-panel",store.lastPathComponent,name]
            if panel != .settings { arguments.append(panel.rawValue) }
        }
        if panel == .discussion {
            guard let step,step.range(of:"^[0-9a-f]{40}$",options:.regularExpression) != nil else {return}
        }
        let key = panel == .settings ? "" : panel.rawValue+"/"+name+"/"+(step ?? "")
        if let child = panels[key], child.isRunning {
            NSRunningApplication(processIdentifier:child.processIdentifier)?.activate(options:[.activateIgnoringOtherApps])
            return
        }
        let child = Process()
        child.executableURL = python
        child.currentDirectoryURL = resources
        child.arguments = arguments
        child.standardError = FileHandle.nullDevice
        let pipe = panel == .discussion ? Pipe():nil
        if let pipe,let step {
            child.arguments?.append(step)
            child.standardOutput=pipe
        } else {child.standardOutput=FileHandle.nullDevice}
        child.terminationHandler = { [weak self] task in
            let data=pipe?.fileHandleForReading.readData(ofLength:43) ?? Data()
            let target=String(decoding:data,as:UTF8.self).trimmingCharacters(in:.newlines)
            DispatchQueue.main.async {
                guard let self else { return }
                if task.terminationStatus==0,target.range(of:"^[0-9a-f]{40}$",options:.regularExpression) != nil { reveal?(target) }
                if self.panels[key] === task { self.panels[key] = nil }
                if task.terminationStatus != 0 {
                    self.alert(self.t("管理窗口打开失败。请检查应用包和本地安装。","Cannot open manager. Check the app bundle and local installation.","管理視窗開啟失敗。請檢查應用程式和本機安裝。"))
                }
                if panel != .recover { self.refresh() }
                if panel == .settings { self.show() }
            }
        }
        do { try child.run(); panels[key] = child }
        catch { alert(t("无法启动管理窗口。","Unable to start manager.","無法啟動管理視窗。")) }
    }
    func openReminder(_ target:ModelTarget) {
        queuedTargets.append(target)
        refresh()
    }
    func drainReminders() {
        guard !queuedTargets.isEmpty,!busy,modelAlerts?.checkingPermission != true else {return}
        let items=queuedTargets
        queuedTargets=[]
        guard modelAlerts?.active==true else {return}
        for target in items {
            guard let p=projects.first(where:{ModelTarget.projectKey($0)==target.project && $0.reminderEligible}) else {
                alert(t("原项目不可用或已暂停。","Original project unavailable or paused.","原專案不可用或已暫停。"));continue
            }
            openTimeline(p,reminder:target)
        }
    }
    func openTimeline(_ project: Project,reminder:ModelTarget?=nil) {
        guard let store,project.valid else { return }
        let key = project.name
        if let existing = timelines[key] {
            if existing.projectRoot == project.root && existing.language == language {
                existing.updateTitle(project)
                existing.show(reminder:reminder)
                return
            }
            existing.window.close()
        }
        let folder = key == "default" ? store : store.appendingPathComponent("projects/"+key)
        let graph = HistoryWindow(project:project,language:language,historyFolder:folder,request:{ [weak self] args,done in
            self?.invoke(["--project",key,"timeline","--lang",self?.language ?? "zh"]+args,done)
        },saveLabel:{ [weak self] payload,done in
            self?.invoke(["--project",key,"model-note"],input:payload,done)
        },report:{ [weak self] in self?.openReport(project) },protect:{ [weak self] in
            self?.openManager(key,panel:.protected)
        },traces:{ [weak self] in
            self?.openManager(key,panel:.traces)
        },closed:{ [weak self] in
            self?.timelines[key] = nil
        })
        graph.openDiscussion = { [weak self,weak graph] id in
            self?.openManager(key,panel:.discussion,step:id) { [weak graph] target in graph?.revealDiscussionStep(target) }
        }
        timelines[key] = graph
        graph.show(reminder:reminder)
    }
    func openReport(_ project: Project) {
        guard let store, project.valid else { return }
        let folder = project.name == "default" ? store : store.appendingPathComponent("projects/"+project.name)
        let page = folder.appendingPathComponent("latest.html")
        guard directPath(page),
              (try? page.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile) == true else {
            alert(t("时间线尚未生成，请稍后再试。","The timeline is not ready yet.","時間軸尚未產生，請稍後再試。"))
            return
        }
        var url = URLComponents(url:page,resolvingAgainstBaseURL:false)!
        if language != "zh" { url.fragment = "lang="+language }
        if let target = url.url { NSWorkspace.shared.open(target) }
    }
    func toggle(_ project: Project) {
        guard project.valid, project.state != "archived" else { return }
        if !project.paused && (project.protection?.watching ?? 0) > 0 {
            alert(t("请先在重点文件保护中逐个验证并取消盯防。","Verify and stop monitoring each file in Protected files first.","請先在重點檔案保護中逐一驗證並取消監看。"))
            return
        }
        if busy {
            // A menu opening can already be refreshing status. Keep the explicit user action.
            if !pendingChanges.contains(where:{ $0.name == project.name }) { pendingChanges.append(project) }
            return
        }
        busy = true
        // Explicit pause/resume is idempotent, even if the displayed status just changed.
        invoke(["--project",project.name,project.paused ? "resume" : "pause"]) { [weak self] result in
            guard let self else { return }
            self.busy = false
            if result == nil { self.alert(self.t("操作失败，请检查后台状态。","Check the recorder status and try again.","操作失敗，請檢查背景狀態。")) }
            self.refresh()
        }
    }
    private func underMaintenance(_ folder:URL) -> Bool {
        var marker = stat()
        return lstat(folder.appendingPathComponent("maintenance").path,&marker) == 0
    }
    func invoke(_ args: [String], input:Data?=nil, _ completion: @escaping (Data?) -> Void) {
        // A timeline opened before an upgrade may still request a project command.
        guard let store, !underMaintenance(store) else { completion(nil); return }
        let command = store.appendingPathComponent("recorder.py")
        guard directPath(command) else { if checking { print("CLI path changed") }; completion(nil);return }
        DispatchQueue.global(qos:.userInitiated).async {
            let proc = Process()
            let pipe = Pipe()
            proc.executableURL = python
            proc.currentDirectoryURL = store
            proc.arguments = ["-IB",command.path] + args
            let incoming = Pipe()
            if input != nil { proc.standardInput=incoming }
            proc.standardOutput = pipe
            proc.standardError = checking ? FileHandle.standardError : FileHandle.nullDevice
            do {
                try proc.run()
                if let input {
                    try? incoming.fileHandleForWriting.write(contentsOf:input)
                    try? incoming.fileHandleForWriting.close()
                }
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                proc.waitUntilExit()
                if checking { print("CLI status",proc.terminationStatus,"read",data.count) }
                let output = proc.terminationStatus == 0 ? data : nil
                DispatchQueue.main.async { completion(output) }
            } catch { if checking { print("Could not launch CLI",error.localizedDescription) };DispatchQueue.main.async { completion(nil) } }
        }
    }
    func refresh() {
        if busy { pendingRefresh = true; return }
        let newLanguage = smallText(shared.appendingPathComponent("trail-history-language")) ?? "zh"
        if newLanguage != language { language = newLanguage; buildMenus() }
        guard let store else { issue = true; display(); return }
        let maintenance = underMaintenance(store)
        installed = !maintenance && files.fileExists(atPath:store.appendingPathComponent("settings.json").path)
            && !files.fileExists(atPath:store.appendingPathComponent("uninstalled").path)
        if !installed { pendingChanges.removeAll(); projects = []; issue = false; display(maintenance:maintenance); return }
        busy = true
        backupReadStarted = Date().timeIntervalSince1970
        invoke(["projects","list","--json"]) { [weak self] data in
            guard let self else { return }
            self.busy = false
            if let data, let rows = try? JSONDecoder().decode([Project].self, from:data),
               !rows.isEmpty, rows.allSatisfy({ $0.valid }) {
                self.projects = rows
                self.issue = false
            } else { self.issue = true; self.projects = [] }
            self.display()
            self.drainReminders()
            while !self.pendingChanges.isEmpty {
                let requested = self.pendingChanges.removeFirst()
                if let current = self.projects.first(where:{ $0.name == requested.name && $0.root == requested.root }),
                   current.state != "archived", current.paused == requested.paused {
                    self.toggle(current)
                    return
                }
            }
            if self.pendingRefresh { self.pendingRefresh = false; self.refresh() }
        }
    }
    private func updateBackup(_ index:Int,_ info:DiscussionBackupInfo) {
        guard let button=backupControls[index]?.button else { return }
        projects[index].discussionBackup=info
        let title=backupTitle(info)
        guard button.title != title else {return}
        button.title=title
        button.image=NSImage(systemSymbolName:info.needsCheck ? "exclamationmark.lock" : "lock.doc",accessibilityDescription:button.title)
        button.contentTintColor = info.due || info.needsCheck ? caution : nil
    }
    // Only visible, enabled vaults need a stat. Deadlines come from the CLI so idle
    // windows advance the reminder without launching Python or rebuilding the page.
    private func checkBackups(at now:TimeInterval=Date().timeIntervalSince1970,done:(()->Void)?=nil) {
        guard !busy,!readingBackups,let store,let list=scroll,let document=list.documentView else { done?();return }
        var changed=[(index:Int,stamp:BackupStamp?)]()
        for (index,watch) in backupControls {
            guard list.documentVisibleRect.intersects(watch.button.convert(watch.button.bounds,to:document)),
                  var info=projects[index].discussionBackup,info.state != "off" else { continue }
            let name=projects[index].name
            let folder=name=="default" ? store : store.appendingPathComponent("projects/"+name)
            let stamp=BackupStamp(folder.appendingPathComponent("discussion-backups/store.sqlite"))
            // A write can race the initial project list. Compare against its start
            // time until we have a file stamp for this card, even after scrolling.
            let needsRead:Bool
            if let previous=watch.stamp { needsRead = previous != stamp }
            else if info.state=="error" { needsRead = stamp != nil }
            else { needsRead = stamp?.changedSince(backupReadStarted) ?? true }
            if needsRead {
                changed.append((index,stamp))
            } else {
                if watch.stamp==nil,let stamp { backupControls[index]?.stamp=stamp }
                if info.updateDue(at:now) { updateBackup(index,info) }
            }
        }
        guard !changed.isEmpty else { done?();return }
        readingBackups=true
        invoke(["projects","backup-status"]+changed.map {projects[$0.index].name}) { [weak self,weak list] data in
            defer { done?() }
            guard let self else {return}
            self.readingBackups=false
            guard let list,list===self.scroll,let data,
                  let rows=try? JSONDecoder().decode([String:DiscussionBackupInfo].self,from:data) else {return}
            for (index,stamp) in changed {
                guard let info=rows[self.projects[index].name] else {continue}
                // Retry a transient lock once without waking Python forever on a damaged file.
                let retry = info.state=="error" && self.projects[index].discussionBackup?.state != "error"
                self.backupControls[index]?.stamp=retry ? nil : stamp
                self.updateBackup(index,info)
            }
        }
    }
    func card(_ project: Project,index:Int) -> NSView {
        let card = NSBox()
        card.boxType = .custom
        card.fillColor = NSColor(name:nil) { style in
            style.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua ?
                NSColor(srgbRed:0.135,green:0.17,blue:0.25,alpha:1) : .white
        }
        card.borderColor = .separatorColor
        card.cornerRadius = 14
        card.borderWidth = 1
        card.contentViewMargins = .zero
        let name = label(project.title,18,.semibold,ink)
        name.toolTip = project.root
        let stateColor: NSColor = project.protection?.alert == true ? caution : project.state == "running" ? tint :
            (project.paused || project.state == "archived" ? secondary : caution)
        let health = label("●  " + state(project), 12, .medium, stateColor)
        health.setContentCompressionResistancePriority(.required, for: .horizontal)
        let storage = project.sync ? t("私有同步","Private sync","私有同步") : t("仅本机","Local only","僅本機")
        let storageLabel = label(storage,12,.medium,secondary)
        storageLabel.setContentCompressionResistancePriority(.required, for:.horizontal)
        let symbol = project.sync ? "lock.icloud" : "internaldrive"
        let mode = NSImageView(image:NSImage(systemSymbolName:symbol,accessibilityDescription:storage) ?? NSImage())
        mode.contentTintColor = secondary
        let headline = stack([name,health,spacer(),stack([mode,storageLabel],spacing:5)])
        if project.traceReview == true {
            let upload = Click(tracesTitle,symbol:"square.and.arrow.up") { [weak self] in
                self?.openManager(project.name,panel:.traces)
            }
            upload.toolTip = "CommonTraces · " + project.title
            upload.setContentCompressionResistancePriority(.required, for:.horizontal)
            headline.addArrangedSubview(upload)
        }
        let count = "\(project.files) " + t("个文件",project.files == 1 ? "file" : "files","個檔案")
        let extra = project.associated == true ? "    ·    " + t("已关联对话","Conversation linked","已關聯對話") : ""
        var detail = count
        if project.promptRecording == false {
            detail += "    ·    " + t("提示词记录已关闭","Prompt recording off","提示詞記錄已關閉")
        }
        if project.rootUnavailable == true {
            detail += "    ·    " + t("请将原目录移回。历史已保留。","Restore the original folder. History is safe.","請將原目錄移回。歷史已保留。")
        } else if project.captureBlocked == true && project.state == "attention" {
            detail += "    ·    " + t("请在项目设置中查看拦截位置","See project settings for affected lines","請在專案設定查看攔截位置")
        } else if let stamp = project.lastChange {
            let formatter = DateFormatter()
            formatter.dateFormat = "MM-dd HH:mm"
            detail += "    ·    " + t("最近留档 ","Last snapshot ","最近留檔 ") + formatter.string(from:Date(timeIntervalSince1970:stamp))
        }
        let summary = label(detail+extra,13,.regular,secondary)
        summary.toolTip = detail+extra
        let actions = stack([Click(timelineTitle,symbol:"clock.arrow.circlepath",primary:true) { [weak self] in self?.openTimeline(project) }],spacing:8)
        if project.state != "archived" {
            if let info = project.protection {
                let protect = Click(protectedTitle,symbol:info.alert ? "exclamationmark.shield.fill" : "shield") { [weak self] in
                    self?.openManager(project.name,panel:.protected)
                }
                protect.toolTip = t("正在盯防的文件数 ","Files monitored ","監看檔案數 ") + String(info.watching)
                actions.addArrangedSubview(protect)
            }
            actions.addArrangedSubview(Click(toggleTitle(project),symbol:project.paused ? "play" : "pause") { [weak self] in self?.toggle(project) })
        }
        actions.addArrangedSubview(spacer())
        actions.addArrangedSubview(Click(t("项目设置…","Settings…","專案設定…"),symbol:"slider.horizontal.3") { [weak self] in self?.openManager(project.name) })
        var lines: [NSView] = [headline,summary]
        if let info = project.discussionBackup {
            let review = Click(backupTitle(info),symbol:info.needsCheck ? "exclamationmark.lock" : "lock.doc") { [weak self] in
                self?.openManager(project.name,panel:.backups)
            }
            review.setContentCompressionResistancePriority(.required,for:.horizontal)
            if info.due || info.needsCheck { review.contentTintColor = caution }
            if info.state != "off" { backupControls[index]=(review,nil) }
            lines[1] = stack([summary,spacer(),review],spacing:6)
        }
        if project.storagePaused {
            let tip = t("源码留档已暂停。请将已核对的导出移出留档目录，再到「项目设置」检查存储。",
                        "Source capture paused. Move reviewed exports out of the archive, then check storage in Settings.",
                        "原始碼留檔已暫停。請將已核對的匯出檔移出留檔目錄，再到「專案設定」檢查儲存空間。")
            if checking { print("Storage warning",health.stringValue,tip) }
            let warning = NSTextField(wrappingLabelWithString:tip)
            warning.font = .systemFont(ofSize:12)
            warning.textColor = caution
            warning.setContentCompressionResistancePriority(.required,for:.vertical)
            warning.setContentCompressionResistancePriority(.defaultLow,for:.horizontal)
            lines.append(warning)
        }
        // A new client or a new surface requires no change in the native app.
        // An older recorder supplies only hook IDs and receipt times.
        let enabled = project.clientSummary ?? (project.hooks + (project.optionalClients ?? [])).map {
            ClientSummary(id:$0,title:$0.capitalized,received:project.clientEvents?[$0])
        }
        if !enabled.isEmpty {
            let formatter = DateFormatter()
            formatter.dateFormat = "MM-dd HH:mm"
            let legend = enabled.map { client in
                let timeText = client.received.map { formatter.string(from:Date(timeIntervalSince1970:$0)) }
                return client.title+"  "+(timeText ?? t("尚无事件","No events yet","尚無事件"))
            }
            let status = enabled.count<3 ? legend.joined(separator:"    ·    ") :
                         enabled.map { $0.title }.joined(separator:"   ·   ")
            let prefix = enabled.count<3 ? t("最近事件","Last event","最近事件") : t("允许记录","Enabled","允許記錄")
            let line = label(prefix+"    "+status,12,.regular,secondary)
            line.toolTip = legend.joined(separator:"\n")+"\n"+t("项目设置中可核对接入状态。","Check client details in Settings.","請在專案設定中核對用戶端狀態。")
            lines.append(line)
        }
        let box = stack(lines+[actions],vertical:true,spacing:7)
        box.setCustomSpacing(12,after:lines.last!)
        box.translatesAutoresizingMaskIntoConstraints = false
        let inside = card.contentView!
        inside.addSubview(box)
        NSLayoutConstraint.activate([box.leadingAnchor.constraint(equalTo:inside.leadingAnchor,constant:20),
            box.trailingAnchor.constraint(equalTo:inside.trailingAnchor,constant:-20),
            box.topAnchor.constraint(equalTo:inside.topAnchor,constant:16),
            box.bottomAnchor.constraint(equalTo:inside.bottomAnchor,constant:-14),
            headline.widthAnchor.constraint(equalTo:box.widthAnchor), actions.widthAnchor.constraint(equalTo:box.widthAnchor)]
            + lines.dropFirst().map { $0.widthAnchor.constraint(lessThanOrEqualTo:box.widthAnchor) })
        return card
    }
    private func welcome() -> NSView {
        let choose=Click(t("选择项目文件夹…","Choose project folder…","選擇專案資料夾…"),symbol:"folder.badge.plus",primary:true) { [weak self] in self?.manage() }
        let intro=stack([
            label(t("从一个项目开始","Start with one project","從一個專案開始"),21,.bold,ink),
            label(t("选好范围，保存代码时自动记录。","Pick a scope. Edits are logged on save.","選好範圍，儲存程式時自動記錄。"),13,.regular,secondary),
            label(t("客户端接入和上传由你决定。","You choose clients and when to share.","用戶端接入和上傳由你決定。"),13,.regular,secondary),
            choose,recoveryButton()],vertical:true,spacing:10)
        intro.setCustomSpacing(20,after:intro.arrangedSubviews[2])
        let sample=stack([label(t("示例时间线","Example timeline","範例時間軸"),12,.semibold,secondary)],vertical:true,spacing:14)
        for (n,text) in [t("测试通过","Tests passed","測試通過"),t("修改 app.py","Edit app.py","修改 app.py"),t("项目起点","Initial snapshot","專案起點")].enumerated() {
            let dot=label(n==0 ? "◉":"●",14,.medium,n==0 ? tint:secondary)
            dot.alignment = .center
            dot.widthAnchor.constraint(equalToConstant:16).isActive=true
            let code=label("V0"+String(2-n),12,.semibold,n==0 ? tint:secondary)
            code.font = .monospacedSystemFont(ofSize:12,weight:.medium)
            sample.addArrangedSubview(stack([dot,code,label(text,14,.medium,ink)]))
        }
        sample.edgeInsets=NSEdgeInsets(top:18,left:22,bottom:18,right:18)
        sample.wantsLayer=true
        sample.layer?.cornerRadius=14
        sample.layer?.backgroundColor=NSColor.controlBackgroundColor.withAlphaComponent(0.76).cgColor
        let row=stack([intro,spacer(),sample],spacing:8)
        row.edgeInsets=NSEdgeInsets(top:14,left:10,bottom:8,right:10)
        sample.widthAnchor.constraint(equalTo:row.widthAnchor,multiplier:0.44).isActive=true
        return row
    }
    func display(maintenance:Bool=false) {
        refreshTime = Date()
        let content = Surface()
        let band = Banner()
        band.appearance = NSAppearance(named:.darkAqua)
        band.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(band)
        NSLayoutConstraint.activate([band.topAnchor.constraint(equalTo:content.topAnchor),
            band.widthAnchor.constraint(equalTo:content.widthAnchor),band.leadingAnchor.constraint(equalTo:content.leadingAnchor),
            band.heightAnchor.constraint(equalToConstant:116)])
        let logo = resources.deletingLastPathComponent().appendingPathComponent("TrailHistory.icns")
        let icon = NSImageView(image:NSImage(contentsOf:logo) ?? NSApp.applicationIconImage)
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.widthAnchor.constraint(equalToConstant:58).isActive = true
        icon.heightAnchor.constraint(equalToConstant:58).isActive = true
        let title = label("TrailHistory",24,.bold,.white)
        let total = projects.filter { $0.state == "running" }.count
        let running = "\(total) / \(projects.count) " + t("正在运行","running","正在執行")
        let firstRun = !installed && !issue && !maintenance && store.map { !files.fileExists(atPath:$0.appendingPathComponent("uninstalled").path) } == true
        let info = firstRun ? t("本地源码时间线","Local source history","本機原始碼時間軸") :
            t("项目留档","Project history","專案留檔") + "    ·    " + (projects.isEmpty ? "v"+appVersion : running)
        let header = stack([icon,stack([title,label(info,13,.regular,NSColor.white.withAlphaComponent(0.79))],vertical:true,spacing:3),spacer()])
        if firstRun {
            let lock=NSImageView(image:NSImage(systemSymbolName:"lock.shield",accessibilityDescription:nil)!)
            lock.contentTintColor = .systemMint
            header.addArrangedSubview(lock)
            header.addArrangedSubview(label(t("无需登录","No sign-in required","無需登入"),13,.medium,.white))
        } else {
            header.addArrangedSubview(Click(t("刷新","Refresh","重新整理"),symbol:"arrow.clockwise") { [weak self] in self?.refresh() })
            header.addArrangedSubview(Click(manageTitle,symbol:"gearshape") { [weak self] in self?.manage() })
        }
        header.appearance = NSAppearance(named:.darkAqua)
        let left:NSView
        if installed {
            let button=Click(reminderTitle,symbol:"bell") { [weak self] in self?.configureReminders() }
            button.controlSize = .regular
            button.font = .systemFont(ofSize:12,weight:.medium)
            button.toolTip=reminderTitle
            button.setContentCompressionResistancePriority(.required,for:.horizontal)
            reminderButton=button
            left=button
        } else {
            left=label(t("关闭窗口后，仍可从菜单栏打开。","Close the window and reopen it from the menu bar.","關閉視窗後，仍可從選單列打開。"),12,.regular,secondary)
        }
        updateReminderControls()
        let footer = stack([left,
                            spacer(),label("v"+appVersion+"  ·  build "+String(appBuild),12,.regular,secondary)])
        let y = scroll?.contentView.bounds.origin.y ?? 0
        let list = NSScrollView()
        scroll = list
        list.drawsBackground = false
        list.hasVerticalScroller = true
        list.autohidesScrollers = true
        list.scrollerStyle = .overlay
        backupControls.removeAll()
        let rows = stack(projects.enumerated().map { card($0.element,index:$0.offset) },vertical:true,spacing:12)
        if firstRun { rows.addArrangedSubview(welcome()) }
        else if projects.isEmpty {
            let heading, text: String
            let customMaintenance = maintenance && store?.lastPathComponent != "trail-history"
            if customMaintenance {
                heading = t("自定义留档正在维护","Custom archive under maintenance","自訂留檔正在維護")
                text = t("请等维护结束后重新检查。如果操作已中断，请沿用原来的安装方式恢复。","Check again after maintenance. If interrupted, recover using your original installation method.","請等維護結束後重新檢查。如果操作已中斷，請沿用原來的安裝方式還原。")
            } else if maintenance {
                heading = t("安装或升级尚未完成","Setup or upgrade incomplete","安裝或升級尚未完成")
                text = t("如果操作已中断，请打开项目管理窗口修复。","If interrupted, open the project manager to repair the installation.","如果操作已中斷，請開啟專案管理視窗修復。")
            } else if issue {
                heading = t("未能读取项目状态","Cannot read local status","無法讀取專案狀態")
                text = t("请检查本机安装。原有留档未更改。","Check your installation. Existing archives are unchanged.","請檢查本機安裝。原有留檔未變更。")
            } else {
                heading = t("从一个项目开始","Start with one project","從一個專案開始")
                text = t("选择要记录的源码范围。默认保存在本机。","Choose the source files to record. Storage is local by default.","選擇要記錄的原始碼範圍。預設保留在本機。")
            }
            let start = stack([label(heading,20,.semibold),label(text,14,.regular,.secondaryLabelColor)],vertical:true,spacing:14)
            if customMaintenance {
                let title = t("重新检查","Check again","重新檢查")
                start.addArrangedSubview(Click(title,symbol:"arrow.clockwise",primary:true) { [weak self] in self?.refresh() })
                if checking { print("Maintenance",title) }
            } else if store != nil {
                let title = maintenance ? t("检查并修复…","Review and repair…","檢查並修復…") : t("设置或恢复项目…","Set up or restore…","設定或還原專案…")
                start.addArrangedSubview(Click(title,symbol:maintenance ? "wrench" : "folder.badge.plus",primary:true) { [weak self] in self?.manage() })
                if checking && maintenance { print("Maintenance",title) }
            }
            start.addArrangedSubview(recoveryButton())
            start.edgeInsets = NSEdgeInsets(top:50,left:8,bottom:8,right:8)
            rows.addArrangedSubview(start)
        }
        let document = FlippedView()
        list.documentView = document
        for child in [header,list,footer] {
            child.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(child)
            child.leadingAnchor.constraint(equalTo:content.leadingAnchor,constant:24).isActive = true
            child.trailingAnchor.constraint(equalTo:content.trailingAnchor,constant:-24).isActive = true
        }
        document.translatesAutoresizingMaskIntoConstraints = false
        rows.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(rows)
        rows.arrangedSubviews.forEach { $0.widthAnchor.constraint(equalTo:rows.widthAnchor).isActive = true }
        NSLayoutConstraint.activate([
            header.topAnchor.constraint(equalTo:content.topAnchor,constant:38),
            list.topAnchor.constraint(equalTo:band.bottomAnchor,constant:18),
            list.bottomAnchor.constraint(equalTo:footer.topAnchor,constant:-12),
            footer.bottomAnchor.constraint(equalTo:content.bottomAnchor,constant:-17),
            document.topAnchor.constraint(equalTo:list.contentView.topAnchor),
            document.leadingAnchor.constraint(equalTo:list.contentView.leadingAnchor),
            document.widthAnchor.constraint(equalTo:list.contentView.widthAnchor),
            rows.topAnchor.constraint(equalTo:document.topAnchor,constant:1),
            rows.bottomAnchor.constraint(equalTo:document.bottomAnchor,constant:-1),
            rows.leadingAnchor.constraint(equalTo:document.leadingAnchor,constant:1),
            rows.trailingAnchor.constraint(equalTo:document.trailingAnchor,constant:-1)])
        window.contentView = content
        content.layoutSubtreeIfNeeded()
        list.contentView.scroll(to:NSPoint(x:0,y:max(0,min(y,document.bounds.height-list.contentView.bounds.height))))
        let alerts=projects.compactMap { $0.protection }.filter { $0.alert }
        let unread=alerts.reduce(0) { $0+$1.unread }
        let badge=alerts.isEmpty ? "" : (unread==0 ? " !" : " • \(unread)")
        status?.length=badge.isEmpty ? NSStatusItem.squareLength : NSStatusItem.variableLength
        if let button=status?.button {
            button.imagePosition = button.image==nil ? .noImage : (badge.isEmpty ? .imageOnly : .imageLeading)
            button.title = (button.image==nil ? "TH":"")+badge
            button.toolTip = "TrailHistory  ·  "+info+(badge.isEmpty ? "":"  ·  "+protectedTitle+badge)
        }
        if checking {
            populate(statusMenu)
            func hasButton(_ view:NSView,_ title:String) -> Bool {
                if let button=view as? Click,button.title==title {return button.isEnabled && button.window===window}
                return view.subviews.contains { hasButton($0,title) }
            }
            let recoveryOK = statusMenu.item(withTitle:recoveryTitle) != nil && (!projects.isEmpty || hasButton(rows,recoveryTitle))
            if projects.isEmpty {print("Recovery",recoveryTitle,recoveryOK)}
            let actions = statusMenu.items.filter { $0.submenu != nil }
            let sizesOK = rows.arrangedSubviews.allSatisfy { $0.bounds.width > 440 && $0.bounds.height >= 80 }
            let controlsOK = !installed || (reminderButton?.title==reminderTitle && reminderButton?.window===window &&
                reminderMenu?.isHidden==false && statusMenu.item(withTitle:reminderTitle+"…") != nil)
            if status==nil {print("system status item absent; reminder controls",controlsOK)}
            let enabled = status==nil && routeIcon != nil && statusMenu.delegate != nil && !issue && sizesOK && controlsOK && recoveryOK
                && actions.count == projects.filter({ $0.state != "archived" }).count
                && zip(actions,projects.filter { $0.state != "archived" }).allSatisfy { action, project in
                    let menu=action.submenu
                    if let info=project.discussionBackup {
                        let title=backupTitle(info)
                        let shown=menu?.item(withTitle:title) != nil && hasButton(rows,title)
                        if info.due {print("Backup menu",title,shown)}
                        if !shown {return false}
                    }
                    return menu?.items.count == (project.protection == nil ? 2 : 3) + (project.traceReview == true ? 1 : 0) + (project.discussionBackup == nil ? 0 : 1)
                        && (menu?.item(withTitle:tracesTitle) != nil) == (project.traceReview == true)
                }
            print("Native window",Int(content.bounds.width),"x",Int(content.bounds.height),
                  "projects", projects.count, "submenus", actions.count, "layout",sizesOK, "ok", enabled)
            if projects.count>1 && projects.contains(where:{$0.displayCode != nil}) {
                for p in projects {
                    let tag=ModelTarget(ModelTarget.projectKey(p),"","").badge(in:projects)
                    if tag.isEmpty || !p.title.hasPrefix(tag) {print("Inconsistent local badge");exit(1)}
                }
            }
            if enabled && CommandLine.arguments.contains("--exercise-backups") {
                guard let i=projects.firstIndex(where:{$0.name=="default"}),let button=backupControls[i]?.button,
                      let info=projects[i].discussionBackup,let deadline=info.nextDue else {exit(1)}
                let focus=window.firstResponder,position=list.contentView.bounds.origin
                checkBackups(at:deadline-1)
                guard button.title==backupsTitle,button.contentTintColor==nil else {exit(1)}
                checkBackups(at:deadline)
                guard button.title==backupTitle(info),button.contentTintColor==caution else {exit(1)}
                print("Backup clock OK")
                fflush(stdout)
                guard readLine()=="refresh" else {exit(1)}
                checkBackups {
                    self.populate(self.statusMenu)
                    let title=self.t("清洗提醒","Review due","清理提醒")+" · 5"
                    guard self.scroll===list,list.contentView.bounds.origin==position,self.window.firstResponder===focus,
                          button.window===self.window,button.title==title,
                          self.statusMenu.items.contains(where:{$0.submenu?.item(withTitle:title) != nil}) else {exit(1)}
                    print("Backup count OK")
                    exit(0)
                }
                return
            }
            if enabled && CommandLine.arguments.contains("--timeline") {
                let name = ProcessInfo.processInfo.environment["TRAIL_TEST_PROJECT"] ?? "default"
                guard let project = projects.first(where:{ $0.name==name }) else { exit(1) }
                openTimeline(project)
                return
            }
            if let filename = ProcessInfo.processInfo.environment["TRAIL_UI_PREVIEW"],
               let rep = content.bitmapImageRepForCachingDisplay(in:content.bounds) {
                content.cacheDisplay(in:content.bounds,to:rep)
                try? rep.representation(using:.png,properties:[:])?.write(to:URL(fileURLWithPath:filename),options:.withoutOverwriting)
            }
            exit(enabled ? 0 : 1)
        }
    }
}
final class FlippedView: NSView {
    override var isFlipped: Bool { true }
}
// Launched as a separate process from the project manager. No project data,
// passwords or reusable approvals enter this process.
private func verifyOwner(_ app: NSApplication) -> Never {
    let prompts = [
        "discussion-purge":["永久移除这份本机对话备份","Permanently remove this local discussion backup","永久移除這份本機對話備份"],
        "review-purge":["永久删除选中的已发送草稿在本机的清洗副本和报告","Permanently remove selected sent drafts’ local copies and reports","永久刪除選取的已傳送草稿在本機的清洗副本和報告"],
        "guard-add":["开启所选文件的本机备份和盯防","Enable local backup and monitoring for the selected file","啟用所選檔案的本機備份和監看"],
        "guard-stop":["取消所选文件的盯防，保留保护副本","Stop watching the selected file and keep its backup","取消監看所選檔案，保留保護副本"],
        "guard-purge":["永久删除所选文件的保护副本和事件","Permanently delete the selected file’s backup and events","永久刪除所選檔案的保護副本和事件"],
        "guard-restore":["用已验证的保护副本恢复原文件","Restore the original file from its verified backup","以已驗證的保護副本還原原檔案"],
        "clear":["永久清空本地时间线","Permanently clear the local timeline","永久清空本機時間軸"],
        "trim":["永久删除所选步骤的本地记录","Permanently remove the selected local steps","永久刪除選定步驟的本機記錄"],
        "undo":["恢复本地时间线","Restore the local timeline","還原本機時間軸"],
        "purge":["永久删除本地撤销副本","Permanently delete the local recovery copy","永久刪除本機復原副本"]
    ]
    let args = CommandLine.arguments
    guard args.count == 4, let labels = prompts[args[2]],
          let index = ["zh","en","zh-Hant"].firstIndex(of:args[3]),
          let nonce = readLine(), nonce.utf8.count == 32,
          nonce.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else { exit(1) }
    let context = LAContext()
    context.touchIDAuthenticationAllowableReuseDuration = 0
    guard context.canEvaluatePolicy(.deviceOwnerAuthentication,error:nil) else { exit(1) }
    app.setActivationPolicy(.accessory)
    DispatchQueue.main.async {
        app.activate(ignoringOtherApps:true)
        context.evaluatePolicy(.deviceOwnerAuthentication,localizedReason:labels[index]) { ok, error in
            DispatchQueue.main.async {
                context.invalidate()
                guard ok && error == nil else { exit(1) }
                FileHandle.standardOutput.write(Data("confirmed \(nonce)\n".utf8))
                exit(0)
            }
        }
    }
    DispatchQueue.main.asyncAfter(deadline:.now()+40) { context.invalidate(); exit(1) }
    app.run()
    exit(1)
}

@main enum TrailDesktop {
    static func main() {
        let app = NSApplication.shared
        if CommandLine.arguments.dropFirst().first == "--verify-owner" { verifyOwner(app) }
        let manager = Trail()
        app.setActivationPolicy(checking ? .accessory : .regular)
        app.delegate = manager
        withExtendedLifetime(manager) { app.run() }
    }
}
