// Opt-in macOS banners. Read only the small, fixed markers for registered stores.
// No project names, prompts, file names or user model labels in the system queue.
import AppKit
import UserNotifications
import CryptoKit

struct ModelTarget {
    let project:String
    let step:String
    let turn:String
    var identifier:String { "model."+project+"."+step+"."+turn }
    init(_ project:String,_ step:String,_ turn:String) {
        self.project=project;self.step=step;self.turn=turn
    }
    init?(_ identifier:String) {
        let parts=identifier.components(separatedBy:".")
        guard parts.count==4,parts[0]=="model",parts[1].count==24,parts[2].count==40,parts[3].count==10,
              parts.dropFirst().allSatisfy({ $0.allSatisfy { $0.isHexDigit } }) else { return nil }
        self.init(parts[1],parts[2],parts[3])
    }
    func matches(_ projectID:String,_ item:HistoryStep)->Bool {
        project==projectID && item.id==step && item.model_note?.key==turn && item.model_note?.missing==true
    }
    static func projectKey(_ p:Project)->String {
        SHA256.hash(data:Data((p.name+"\u{0}"+p.root).utf8)).prefix(12).map { String(format:"%02x",$0) }.joined()
    }
    // Never copy a project title, even if the folder looks like a badge.
    func badge(in projects:[Project])->String {
        guard projects.count>1,let code=projects.first(where:{Self.projectKey($0)==project})?.displayCode,
              (6...24).contains(code.count),project.uppercased().hasPrefix(code) else {return ""}
        return "["+code+"] "
    }
}

struct ModelBatch:Decodable {
    struct Row:Decodable {
        let id,key,client,role:String
        let n,time:Int
        var clientTitle:String? {
            ["codex":"Codex","claude":"Claude Code","gemini":"Gemini CLI","deepseek":"DeepSeek Harness",
             "antigravity":"Antigravity","opencode":"OpenCode","kimi":"Kimi Code","zcode":"ZCode"][client]
        }
    }
    let rows:[Row]
}

// One banner per turn. Bursts across projects share a global cooldown, with
// excess items kept in the timeline rather than replayed as a backlog.
struct ModelThrottle {
    var seen=[String:Int]()
    var last=0
    mutating func take(_ items:[(ModelTarget,ModelBatch.Row)],now:Int,since:Int)->[(ModelTarget,ModelBatch.Row)] {
        seen=seen.filter { $0.value>now-3600 && $0.value>=since }
        var chosen=[(ModelTarget,ModelBatch.Row)]()
        var fallback:(ModelTarget,ModelBatch.Row)?
        for (target,row) in items.sorted(by:{$0.1.time>$1.1.time}) {
            let key=target.project+target.turn
            guard row.time>=since,row.time>now-3600,row.time<=now,row.n>0,seen[key]==nil,
                  row.clientTitle != nil, ModelTarget(target.identifier) != nil else {continue}
            seen[key]=row.time
            guard now-last>=300,row.time>now-180,chosen.count<2 else {continue}
            if chosen.first?.0.project != target.project {chosen.append((target,row))}
            else if fallback==nil {fallback=(target,row)}
        }
        if chosen.count==1,let fallback {chosen.append(fallback)}
        if !chosen.isEmpty {last=now}
        return chosen
    }
}

final class ModelAlerts:NSObject,UNUserNotificationCenterDelegate {
    private weak var app:Trail?
    private var timer:Timer?
    private var throttle=ModelThrottle()
    private var stamps=[String:String]()
    private let pref=ReminderPreference(shared.appendingPathComponent("trail-history-model-alerts"))
    private let center=UNUserNotificationCenter.current()
    private let defaults=UserDefaults.standard
    private var generation=0
    private var querying=false
    private var requesting=false
    private var posting=false
    private var writeFailed=false
    private var wanted:Bool {pref.wanted}
    var active:Bool {pref.since != nil}
    var checkingPermission:Bool {wanted && pref.permission == .unchecked}
    var state:NSControl.StateValue {active ? .on : wanted ? .mixed : .off}

    init(_ app:Trail) {
        self.app=app
        super.init()
        center.delegate=self
        if wanted {
            throttle.seen=defaults.dictionary(forKey:"modelReminderSeen") as? [String:Int] ?? [:]
            throttle.last=defaults.integer(forKey:"modelReminderLast")
            start()
        }
    }
    var caption:String {
        guard let app else {return ""}
        if writeFailed {return app.t("型号提醒 · 存储异常","Reminders · Save failed","型號提醒 · 儲存異常")}
        if !wanted {return app.t("缺型号时通知我","Notify me of missing models","缺型號時通知我")}
        if active {return app.t("型号提醒 · 已开启","Model reminders · On","型號提醒 · 已開啟")}
        if requesting || checkingPermission {return app.t("型号提醒 · 请求中","Model reminders · Requesting","型號提醒 · 請求中")}
        return app.t("型号提醒 · 等待系统允许","Model reminders · Awaiting permission","型號提醒 · 等待系統允許")
    }
    func configure() {
        guard let app else {return}
        let panel=NSAlert()
        if !wanted {
            panel.messageText=app.t("开启型号提醒？","Enable model reminders?","開啟型號提醒？")
            panel.informativeText=app.t("通知只显示新调用的项目短编号、客户端、角色、步骤号和时间。系统暂未允许时会记住选择，允许后自动生效。","Previews may show a project code, client, role, step and time for new calls. Your choice is saved even if macOS allows notifications later.","通知只顯示新呼叫的專案短編號、用戶端、角色、步驟號和時間。系統暫未允許時會記住選擇，允許後自動生效。")
            panel.addButton(withTitle:app.t("开启","Enable","開啟"))
        } else {
            panel.messageText=caption
            let help=app.t("在「系统设置 → 通知 → TrailHistory」中允许通知。放行后会自动提醒新调用，无需再次开启。","Allow TrailHistory in System Settings → Notifications. New calls will be eligible automatically.","在「系統設定 → 通知 → TrailHistory」中允許通知。允許後會自動提醒新呼叫，無需再次開啟。")
            if active {
                panel.informativeText=app.t("每轮最多提醒一次，所有项目合计每 5 分钟最多两条。关掉此处的提醒后，系统授权不会自动打开它。","At most two per five minutes across all projects, once per turn. Turning reminders off here overrides macOS permission.","每輪最多提醒一次，所有專案合計每 5 分鐘最多兩條。在這裡關閉後，系統授權不會自動開啟。")
            } else if writeFailed {
                panel.informativeText=app.t("无法更新本机偏好，提醒已暂停。请检查可用空间和偏好文件。","Cannot update local preferences. Reminders are paused. Check disk space and file permissions.","無法更新本機偏好，提醒已暫停。請檢查可用空間和偏好檔案。")
            } else {panel.informativeText=help}
            panel.addButton(withTitle:app.t("打开通知设置","Notification Settings","打開通知設定"))
            panel.addButton(withTitle:app.t("关闭提醒","Turn Off Reminders","關閉提醒"))
        }
        panel.addButton(withTitle:app.t("取消","Cancel","取消"))
        NSApp.activate(ignoringOtherApps:true)
        let choice=panel.runModal()
        do {
            if !wanted && choice == .alertFirstButtonReturn {
                try pref.enable()
                start(request:true)
            } else if wanted && choice == .alertSecondButtonReturn {
                try pref.disable()
                generation += 1
                querying=false;requesting=false;posting=false;writeFailed=false
                timer?.invalidate();timer=nil
                discard()
                app.updateReminderControls()
            } else if wanted && choice == .alertFirstButtonReturn {
                openSettings()
            }
        } catch {app.alert(app.t("无法保存提醒偏好。请检查可用空间和权限。","Cannot save reminder preferences. Check space and permissions.","無法儲存提醒偏好。請檢查可用空間及權限。"))}
    }
    private func openSettings() {
        let pane:String
        if #available(macOS 13,*) {
            pane="com.apple.Notifications-Settings.extension?id="+(Bundle.main.bundleIdentifier ?? "")
        } else {pane="com.apple.preference.notifications"}
        if let url=URL(string:"x-apple.systempreferences:"+pane),NSWorkspace.shared.open(url) {return}
        if let app {app.alert(app.t("请在系统设置 → 通知中选择 TrailHistory。","Select TrailHistory in System Settings → Notifications.","請在系統設定 → 通知中選擇 TrailHistory。"))}
    }
    private func start(request:Bool=false) {
        timer?.invalidate()
        timer=Timer.scheduledTimer(withTimeInterval:30,repeats:true) { [weak self] _ in self?.refresh(poll:true) }
        timer?.tolerance=4
        app?.updateReminderControls()
        refresh(request:request)
    }
    // A settings change in another app has no reliable foreground callback.
    // Reuse the existing timer; while blocked, never open project markers.
    func refresh(request:Bool=false,poll:Bool=false) {
        guard wanted,!querying else {return}
        querying=true
        let token=generation
        center.getNotificationSettings { [weak self] settings in
            DispatchQueue.main.async {
                guard let self,self.generation==token,self.wanted else {return}
                self.querying=false
                if settings.authorizationStatus == .notDetermined && self.requesting {return}
                if settings.authorizationStatus == .notDetermined && request {
                    self.requesting=true
                    self.app?.updateReminderControls()
                    self.center.requestAuthorization(options:[.alert]) { [weak self] _,error in
                        DispatchQueue.main.async {
                            guard let self,self.generation==token,self.wanted else {return}
                            self.requesting=false
                            self.refresh()
                            if error != nil,let app=self.app {
                                app.alert(app.t("系统无法完成授权。已记住提醒选择。请将 TrailHistory 放入「应用程序」并重新打开，再检查系统通知设置。","macOS could not finish authorization. Your choice is saved. Move TrailHistory to Applications, reopen it and check Notifications.","系統無法完成授權。已記住提醒選擇。請將 TrailHistory 放入「應用程式」並重新打開，再檢查系統通知設定。"))
                            }
                        }
                    }
                    return
                }
                let permission:ReminderPreference.Permission
                switch settings.authorizationStatus {
                case .authorized,.provisional:
                    permission=settings.alertSetting == .disabled && settings.notificationCenterSetting == .disabled ? .denied : .allowed
                case .notDetermined:permission = .unknown
                default:permission = .denied
                }
                let wasActive=self.active
                let firstCheck=self.checkingPermission
                let now=Int(Date().timeIntervalSince1970)
                do {try self.pref.apply(permission,now:now);self.writeFailed=false}
                catch {self.writeFailed=true}
                if (wasActive || firstCheck) && !self.active {
                    self.generation += 1;self.posting=false;self.requesting=false;self.discard()
                }
                self.app?.updateReminderControls()
                if firstCheck {self.app?.drainReminders()}
                if poll,let since=self.pref.since {self.check(now:now,since:since)}
            }
        }
    }
    private func discard() {
        stamps.removeAll()
        throttle=ModelThrottle()
        center.removeAllDeliveredNotifications()
        defaults.removeObject(forKey:"modelReminderSeen")
        defaults.removeObject(forKey:"modelReminderLast")
        app?.discardPendingReminders()
    }
    private func check(now:Int,since:Int) {
        guard !posting,let app,let store=app.store,!app.busy,!app.issue else {return}
        var items=[(ModelTarget,ModelBatch.Row)]()
        for p in app.projects where p.reminderEligible {
            let folder=p.name=="default" ? store:store.appendingPathComponent("projects/"+p.name)
            let file=folder.appendingPathComponent("model-reminders.json")
            var st=stat()
            guard lstat(file.path,&st)==0,st.st_nlink==1,st.st_size<=16384 else {continue}
            let marker="\(st.st_ino).\(st.st_mtimespec.tv_sec).\(st.st_mtimespec.tv_nsec)"
            guard stamps[p.name] != marker,directPath(file),!files.fileExists(atPath:folder.appendingPathComponent("paused").path),let text=smallText(file,max:16384),
                  let batch=try? JSONDecoder().decode(ModelBatch.self,from:Data(text.utf8)) else {continue}
            stamps[p.name]=marker
            let key=ModelTarget.projectKey(p)
            for row in batch.rows.prefix(32) { items.append((ModelTarget(key,row.id,row.key),row)) }
        }
        guard !items.isEmpty else {return}
        let previous=throttle.last
        let selected=throttle.take(items,now:now,since:since)
        let token=generation
        var pending=selected.count
        var accepted=false
        posting=pending>0
        defaults.set(throttle.seen,forKey:"modelReminderSeen")
        defaults.set(throttle.last,forKey:"modelReminderLast")
        for (target,row) in selected {
            let role=row.role=="child" ? app.t("子代理","Subagent","子代理") : row.role=="main" ? app.t("主会话","Main session","主對話") : app.t("角色待确认","Role unknown","角色待確認")
            let content=UNMutableNotificationContent()
            let time=DateFormatter.localizedString(from:Date(timeIntervalSince1970:Double(row.time)),dateStyle:.none,timeStyle:.short)
            content.title="\(row.clientTitle!) · \(role) · #\(row.n) · \(time)"
            content.body=target.badge(in:app.projects)+app.t("未收到具体型号。点此选择或输入，可跳过。","Missing model. Click to select or type one. Optional.","未收到具體型號。點此選擇或輸入，可跳過。")
            center.add(UNNotificationRequest(identifier:target.identifier,content:content,trigger:nil)) { [weak self] error in
                DispatchQueue.main.async {
                    guard let self else {return}
                    guard self.generation==token,self.active else {
                        self.center.removeDeliveredNotifications(withIdentifiers:[target.identifier])
                        return
                    }
                    pending-=1
                    if error==nil {accepted=true}
                    else {
                        self.throttle.seen.removeValue(forKey:target.project+target.turn)
                        self.stamps.removeAll()
                        self.defaults.set(self.throttle.seen,forKey:"modelReminderSeen")
                    }
                    if pending==0 {
                        self.posting=false
                        if !accepted {
                            self.throttle.last=previous
                            self.defaults.set(previous,forKey:"modelReminderLast")
                            self.refresh()
                        }
                    }
                }
            }
        }
    }
    func userNotificationCenter(_ center:UNUserNotificationCenter,willPresent notification:UNNotification,withCompletionHandler done:@escaping (UNNotificationPresentationOptions)->Void) {
        DispatchQueue.main.async { [weak self] in done(self?.active==true ? [.banner,.list] : []) }
    }
    func userNotificationCenter(_ center:UNUserNotificationCenter,didReceive response:UNNotificationResponse,withCompletionHandler done:@escaping ()->Void) {
        let identifier=response.notification.request.identifier
        let open=response.actionIdentifier==UNNotificationDefaultActionIdentifier
        DispatchQueue.main.async { [weak self] in
            defer {done()}
            if open,let target=ModelTarget(identifier),self?.wanted==true {self?.app?.openReminder(target)}
        }
    }
}

// Reuse one form for direct step clicks, the missing list and notification links.
// Changing the target always clears unsaved text, suggestions and consent.
final class ModelForm:NSObject {
    let alert=NSAlert()
    let picker=NSPopUpButton()
    let field=NSComboBox()
    let custom=NSButton(checkboxWithTitle:"",target:nil,action:nil)
    private var unknownButton:NSButton?
    private var clearButton:NSButton?
    let reuse=NSButton(checkboxWithTitle:"",target:nil,action:nil)
    let session=NSButton(checkboxWithTitle:"",target:nil,action:nil)
    private let context=NSTextField(wrappingLabelWithString:"")
    private let status=label("",12,.medium,caution)
    private let language:String
    private let options:[HistoryStep]
    private var chosen:HistoryStep {options[max(0,picker.indexOfSelectedItem)]}
    private func t(_ zh:String,_ en:String,_ traditional:String)->String {
        language=="en" ? en : language=="zh-Hant" ? traditional : zh
    }
    init(project:String,step:HistoryStep,others:[HistoryStep],language:String) {
        self.language=language
        options=others.isEmpty ? [step]:others
        super.init()
        let note=step.model_note!
        alert.messageText=note.manual==true ? t("本人说明","Personal note","本人說明"):t("确认这一步的执行型号","Identify the model for this step","確認這一步的執行型號")
        let info = note.manual == true || note.reported
            ? t("仅存本机，不改变作者或测试结果。","Local only. Authorship and checks stay unchanged.","僅存本機，不改變作者或測試結果。")
            : t("默认保存在本机。投稿时可选择附到备注，不改变作者或测试结果。","Saved locally. You can include it in draft notes. Authorship and checks stay unchanged.","預設儲存在本機。投稿時可選擇附到備註，不改變作者或測試結果。")
        alert.informativeText=String(project.prefix(64))+"  ·  "+info
        for item in options {
            picker.addItem(withTitle:"#\(item.n)   \(item.source)  ·  \(item.action)  ·  \(item.model_note?.key ?? "")")
        }
        picker.target=self
        picker.action=#selector(reset)
        picker.isHidden=options.count==1
        context.font = .systemFont(ofSize:13)
        context.textColor = .secondaryLabelColor
        context.maximumNumberOfLines=6
        field.isEditable=true
        field.placeholderString=t("选择或输入公开型号，不确定可取消","Select or type a public model ID, or cancel","選擇或輸入公開型號，不確定可取消")
        field.controlSize = .large
        field.font = .systemFont(ofSize:15)
        let extra:CGFloat=options.contains(where:{$0.model_note?.can_session==true}) ? 29:0
        let panel=NSView(frame:NSRect(x:0,y:0,width:400,height:276+extra))
        for view in [picker,context,field,custom,reuse,session,status] as [NSView] {panel.addSubview(view)}
        picker.frame=NSRect(x:0,y:240+extra,width:400,height:30)
        if options.count==1 {
            let selected=label("#\(step.n)  ·  \(step.source)  ·  \(step.action)",14,.semibold,ink)
            selected.frame=NSRect(x:2,y:241+extra,width:396,height:24)
            panel.addSubview(selected)
        }
        context.frame=NSRect(x:2,y:139+extra,width:396,height:97)
        field.frame=NSRect(x:0,y:98+extra,width:400,height:34)
        custom.frame=NSRect(x:0,y:65+extra,width:400,height:27)
        custom.title=t("自定义型号（请勿输入密钥或内部地址）","Custom model ID (no secrets or internal URLs)","自訂型號（請勿輸入密鑰或內部位址）")
        reuse.frame=NSRect(x:0,y:33+extra,width:400,height:27)
        session.frame=NSRect(x:0,y:33,width:400,height:27)
        session.title=t("本主会话从本轮起沿用，手动换型时请更正","Main session from this turn. Correct if you switch.","本主對話從本輪起沿用，手動換型時請更正")
        for button in [reuse,session] {
            button.target=self
            button.action=#selector(scopeChanged(_:))
        }
        status.frame=NSRect(x:2,y:4,width:396,height:23)
        alert.accessoryView=panel
        let clear=t("撤回补填","Clear label","撤回補填")
        alert.addButton(withTitle:note.reported ? clear:t("保存到本机","Save locally","儲存至本機"))
        alert.addButton(withTitle:t("取消","Cancel","取消")).keyEquivalent="\u{1b}"
        if note.reported {alert.buttons[0].keyEquivalent=""}
        if !note.reported && !note.value.isEmpty {clearButton=alert.addButton(withTitle:clear)}
        if !note.reported && note.manual != true && note.value != "unknown" {
            unknownButton=alert.addButton(withTitle:t("保留未知","Keep unknown","保留未知"))
        }
        reset()
    }
    @objc private func scopeChanged(_ sender:NSButton) {
        if sender === reuse {session.state = .off} else {reuse.state = .off}
    }
    @objc func reset() {
        let note=chosen.model_note!
        context.stringValue=note.hint ?? ""
        field.removeAllItems()
        field.addItems(withObjectValues:note.choices)
        field.stringValue=note.value=="unknown" ? "":note.value
        custom.isHidden=note.reported
        custom.state=note.custom==true ? .on:.off
        field.isEnabled = !note.reported
        alert.window.initialFirstResponder=note.reported ? alert.buttons[1]:field
        reuse.isHidden=note.can_turn != true
        reuse.state=note.turn==true && !reuse.isHidden ? .on:.off
        session.isHidden=note.can_session != true
        session.state=note.session==true && !session.isHidden ? .on:.off
        let source=note.scope=="session" ? t("本会话沿用 ","Session preference ","本對話沿用 "):t("本轮沿用 ","Turn label ","本輪沿用 ")
        let n=note.count ?? 1
        reuse.title=t("本轮缺失步骤沿用（现有 \(n) 步，含后续）","Use for missing steps in this turn (\(n) now + future)","本輪缺失步驟沿用（現有 \(n) 步，含後續）")
        status.stringValue=note.reported ? t("已有回执，可撤回旧标注。","Client report arrived. You can clear the old label.","已有回條，可撤回舊標註。") :
            note.value=="unknown" ? t("已保留未知。知道型号后仍可填写。","Kept unknown. You can add the model later.","已保留未知。知道型號後仍可填寫。") :
            note.inherited.map { source+($0=="unknown" ? t("型号未知","Model unknown","型號未知"):$0) } ??
            (note.choices.isEmpty ? t("不知道可以跳过，无需猜测。","Skip if unsure. No guessing needed.","不知道可以跳過，無需猜測。"):
             t("下拉项来自近期记录，仅供参考。","Recent IDs are suggestions only.","下拉選項來自近期紀錄，僅供參考。"))
    }
    func payload(remove:Bool,unknown:Bool=false)->Data? {
        let note=chosen.model_note!
        let value=remove ? "":unknown ? "unknown":field.stringValue.trimmingCharacters(in:.whitespacesAndNewlines)
        guard remove || (!value.isEmpty && value.utf8.count<=64) else {return nil}
        return try? JSONSerialization.data(withJSONObject:["id":chosen.id,"value":value,"previous":note.value,"custom":custom.state == .on,
             "session":!remove && value != "unknown" && !session.isHidden && session.state == .on,"was_session":note.session==true,
             "turn":!remove && !reuse.isHidden && reuse.state == .on,"was_turn":note.turn==true] as [String:Any])
    }
    func show(_ window:NSWindow,completion:@escaping (ModelForm,HistoryStep,Data?)->Void) {
        alert.beginSheetModal(for:window) { [self] response in
            let button=alert.buttons.enumerated().first { $0.offset+NSApplication.ModalResponse.alertFirstButtonReturn.rawValue==response.rawValue }?.element
            guard let button,button === alert.buttons[0] || button === clearButton || button === unknownButton else {
                completion(self,chosen,nil);return
            }
            let remove=chosen.model_note?.reported==true || button === clearButton
            guard let request=payload(remove:remove,unknown:button === unknownButton) else {invalid();show(window,completion:completion);return}
            completion(self,chosen,request)
        }
    }
    func invalid() {
        status.stringValue=t("请检查拼写。新型号可勾选自定义，勿填敏感信息。","Check spelling or select Custom for new public IDs.","請檢查拼字。新型號可勾選自訂，勿填敏感資訊。")
    }
}
