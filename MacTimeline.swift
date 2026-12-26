// Read-only native version and branch graph. All history access goes through the scoped CLI.
import AppKit

private struct HistoryData: Decodable {
    let rows: [HistoryNode]
    let refs: [String]
    let current: String
    let available, truncated: Bool
}
private struct HistoryStep: Decodable {
    let n: Int
    let id, source, action, info, result, tone: String
    let context: String?
    var contextTitle:String { context?.trimmingCharacters(in:.whitespacesAndNewlines) ?? "" }
}
private struct HistoryNode: Decodable {
    let id, short, label, group, title, summary, state, state_text, time, detail: String
    let refs, parents, files: [String]
    let steps: [HistoryStep]
    let hints: [String:String]
    let lane: Int
    let lines: [[Int]]
    let boundary, files_truncated: Bool
    var searchText: String {
        let words = [id,label,group,title,summary,state_text,time,detail] + refs + files
        let events = steps.map { "#\($0.n) \($0.source) \($0.id) \($0.info) \($0.action) \($0.result)" }
        return (words + events + Array(hints.values)).joined(separator:"\n").lowercased()
    }
    var tone: NSColor {
        switch state {
        case "current","head":return tint
        case "reverted","side":return caution
        case "restored","merged","repeat":return routeColor(2)
        default:return secondary
        }
    }
}
private struct HistoryDiff: Decodable {
    let text, notice: String
    let truncated: Bool
}
private struct Comparison: Decodable {
    let files: [String]
    let files_truncated: Bool
    let notice: String
}

private func adaptive(_ light: Int, _ dark: Int) -> NSColor {
    NSColor(name:nil) { appearance in
        let rgb = appearance.bestMatch(from:[.aqua,.darkAqua]) == .darkAqua ? dark : light
        return NSColor(srgbRed:CGFloat(rgb>>16)/255,green:CGFloat((rgb>>8)&255)/255,blue:CGFloat(rgb&255)/255,alpha:1)
    }
}
private let routes = [adaptive(0x325DB7,0x87B2FF),adaptive(0x07806D,0x67D3BC),
                      adaptive(0x7E51B0,0xC3A4FA),adaptive(0xAA5C0A,0xF1B770),adaptive(0xB04763,0xFD91AB)]
private let paper = adaptive(0xFFFFFF,0x1D2431)
private let subtle = adaptive(0xF6F8FC,0x181F2B)
private let divider = adaptive(0xE3E8F1,0x333C4C)
private let focus = adaptive(0xEAF1FF,0x223956)
private func routeColor(_ lane:Int) -> NSColor { routes[lane % routes.count] }

// Draw only visible rows. Search can jump without discarding intermediate edges.
private final class RouteList: NSView {
    let height:CGFloat = 74
    var nodes = [HistoryNode]()
    var widest = 0
    var selected: Int? { didSet { needsDisplay = true } }
    var marked: String? { didSet { needsDisplay = true } }
    var matches = Set<Int>() { didSet { needsDisplay = true } }
    var choose: ((Int)->Void)?
    var activate: (()->Void)?
    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    func populate(_ rows:[HistoryNode]) {
        nodes = rows
        widest = rows.reduce(0) { max($0,$1.lane) }
        setFrameSize(NSSize(width:superview?.bounds.width ?? 440,height:CGFloat(rows.count)*height))
        needsDisplay = true
    }
    override func mouseDown(with event:NSEvent) {
        window?.makeFirstResponder(self)
        let index = Int(floor(convert(event.locationInWindow,from:nil).y/height))
        guard nodes.indices.contains(index) else { return }
        choose?(index)
        if event.clickCount==2 { activate?() }
    }
    override func keyDown(with event:NSEvent) {
        guard !nodes.isEmpty else { return }
        var i = selected ?? 0
        switch event.keyCode {
        case 125:i+=1
        case 126:i-=1
        case 115:i=0
        case 119:i=nodes.count-1
        case 36,76:activate?();return
        default:super.keyDown(with:event);return
        }
        choose?(min(nodes.count-1,max(0,i)))
    }
    func reveal(_ i:Int) {
        scrollToVisible(NSRect(x:0,y:CGFloat(i)*height,width:1,height:height))
        setAccessibilityLabel(nodes[i].label+" · "+nodes[i].title+" · "+nodes[i].state_text)
    }
    @discardableResult private func text(_ value:String, _ x:CGFloat, _ y:CGFloat, _ maxX:CGFloat,
                                       _ font:NSFont, _ color:NSColor, _ pill:Bool=false) -> CGFloat {
        guard !value.isEmpty,maxX>x+9 else { return x }
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingTail
        let s = NSAttributedString(string:value,attributes:[.font:font,.foregroundColor:color,.paragraphStyle:style])
        let width = min(maxX-x,ceil(s.size().width)+(pill ? 14:1))
        if pill {
            color.withAlphaComponent(0.11).setFill()
            NSBezierPath(roundedRect:NSRect(x:x,y:y-10,width:width,height:20),xRadius:5,yRadius:5).fill()
        }
        s.draw(in:NSRect(x:x+(pill ? 7:0),y:y-round(s.size().height/2),width:max(0,width-(pill ? 13:0)),height:22))
        return x+width+8
    }
    override func draw(_ rect:NSRect) {
        paper.setFill()
        rect.fill()
        guard !nodes.isEmpty else { return }
        let start = max(0,Int(rect.minY/height)-1)
        let end = min(nodes.count,Int(rect.maxY/height)+2)
        guard start<end else { return }
        let width = bounds.width
        let pitch = min(19,max(2,(width*0.33-36)/CGFloat(max(1,widest))))
        func x(_ lane:Int)->CGFloat { 23+CGFloat(lane)*pitch }
        let left = min(x(widest)+22,width*0.40)
        let right = width-20
        for i in start..<end {
            let y = CGFloat(i)*height
            if i==selected || matches.contains(i) {
                (i==selected ? focus : caution.withAlphaComponent(0.07)).setFill()
                NSRect(x:0,y:y,width:width,height:height).fill()
            }
            divider.setFill()
            NSRect(x:left,y:y+height-1,width:max(1,width-left),height:1).fill()
        }
        for i in start..<end {
            let y = (CGFloat(i)+0.5)*height
            for line in nodes[i].lines where line.count==3 {
                let path = NSBezierPath()
                let a=x(line[0]),b=x(line[1])
                path.move(to:NSPoint(x:a,y:y))
                path.curve(to:NSPoint(x:b,y:y+height),controlPoint1:NSPoint(x:a,y:y+height*0.54),
                           controlPoint2:NSPoint(x:b,y:y+height*0.46))
                path.lineCapStyle = .round
                path.lineWidth = 2.5
                routeColor(line[2]).setStroke()
                path.stroke()
            }
        }
        for i in start..<end {
            let node=nodes[i], y=(CGFloat(i)+0.5)*height, cx=x(node.lane)
            let color=routeColor(node.lane)
            func dot(_ radius:CGFloat) -> NSBezierPath {
                NSBezierPath(ovalIn:NSRect(x:cx-radius,y:y-radius,width:2*radius,height:2*radius))
            }
            let radius=min(5.5,max(2,pitch*0.33))
            let bg=i==selected ? focus : paper
            bg.setFill()
            dot(radius+2).fill()
            color.setStroke()
            let outer=dot(radius)
            outer.lineWidth=2
            if !node.boundary { color.setFill();outer.fill() }
            outer.stroke()
            if i==selected || marked==node.id {
                let ring=dot(radius+4)
                ring.lineWidth=2
                ring.stroke()
                bg.setFill()
                dot(2).fill()
            }
            let small=NSFont.systemFont(ofSize:11.5,weight:.medium)
            let mono=NSFont.monospacedSystemFont(ofSize:12,weight:.semibold)
            let showSummary = !node.summary.isEmpty && !node.steps.isEmpty
            let header = y-(showSummary ? 21:12)
            let tags = y+(showSummary ? 0:13)
            let lead=text(node.label,left,header,right,mono,color)
            let time=String(node.time.suffix(11))
            let stampWidth=ceil((time as NSString).size(withAttributes:[.font:small]).width)
            let trailing=(right-lead)>stampWidth+140 ? right-stampWidth-1 : right
            text(node.title,lead,header,trailing-6,.systemFont(ofSize:14,weight:.semibold),ink)
            if trailing != right { text(time,trailing,header,right,small,secondary) }
            var pos=left
            if node.id==marked { pos=text("◆",pos,tags,right,small,color) }
            pos=text(node.state_text+(node.boundary ? " ⋯":""),pos,tags,right,small,node.tone,
                     !["continued","mainline"].contains(node.state))
            if !node.refs.isEmpty { pos=text(node.refs.joined(separator:"  ·  "),pos,tags,right-40,small,color,true) }
            if !node.group.isEmpty { pos=text(node.group,pos,tags,right,small,color,true) }
            text(node.summary,showSummary ? left:pos,showSummary ? y+21:tags,right,small,secondary)
        }
    }
}

// All controls use points. The two panes adapt to the available window without squeezing the graph.
private final class HistoryCanvas: NSView {
    var arrange: ((NSSize)->Void)?
    var split:CGFloat=0
    var top:CGFloat=0
    override var isFlipped:Bool { true }
    override func layout() {
        super.layout()
        arrange?(bounds.size)
    }
    override func draw(_ rect:NSRect) {
        paper.setFill();rect.fill()
        subtle.setFill()
        NSRect(x:0,y:0,width:bounds.width,height:top).fill()
        NSRect(x:split,y:top,width:bounds.width-split,height:bounds.height-top).fill()
        divider.setFill()
        NSRect(x:0,y:top-1,width:bounds.width,height:1).fill()
        NSRect(x:split,y:top,width:1,height:bounds.height-top).fill()
    }
}

private final class HistoryFiles: NSButton {
    var actionBlock:(()->Void)?
    private let name,caption,kind:String
    init(_ item:String,hint:String,action:@escaping ()->Void) {
        name=String(item.dropFirst(2))
        kind=String(item.prefix(1))
        caption=hint
        actionBlock=action
        super.init(frame:.zero)
        isBordered=false
        title=name
        toolTip=[name,caption].filter{ !$0.isEmpty }.joined(separator:"\n")
        target=self
        self.action = #selector(activate)
        setAccessibilityLabel(toolTip)
        focusRingType = .exterior
    }
    required init?(coder:NSCoder) { fatalError() }
    @objc private func activate() { actionBlock?() }
    override var isFlipped:Bool { true }
    override func draw(_ dirtyRect:NSRect) {
        let color: NSColor = kind=="A" ? tint : (kind=="D" ? routes[4] : routes[0])
        (isHighlighted ? focus : paper).setFill()
        let box=NSBezierPath(roundedRect:bounds.insetBy(dx:1,dy:1),xRadius:8,yRadius:8)
        box.fill()
        divider.setStroke();box.stroke()
        let cy = bounds.midY
        color.withAlphaComponent(0.11).setFill()
        NSBezierPath(roundedRect:NSRect(x:12,y:cy-11,width:22,height:22),xRadius:5,yRadius:5).fill()
        let letter: [NSAttributedString.Key:Any] = [.foregroundColor:color,.font:NSFont.monospacedSystemFont(ofSize:12,weight:.bold)]
        (kind as NSString).draw(at:NSPoint(x:19,y:cy-7.5),withAttributes:letter)
        let style=NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingMiddle
        let available=bounds.width-73
        (name as NSString).draw(in:NSRect(x:45,y:cy-(caption.isEmpty ? 9:18),width:available,height:20),
                                withAttributes:[.font:NSFont.monospacedSystemFont(ofSize:12.5,weight:.medium),.foregroundColor:ink,.paragraphStyle:style])
        if !caption.isEmpty {
            (caption as NSString).draw(in:NSRect(x:45,y:cy+2,width:available,height:18),withAttributes:[
                .font:NSFont.systemFont(ofSize:11.5),.foregroundColor:secondary,.paragraphStyle:style])
        }
        ("›" as NSString).draw(at:NSPoint(x:bounds.maxX-20,y:cy-13),withAttributes:[
            .font:NSFont.systemFont(ofSize:18,weight:.medium),.foregroundColor:secondary])
    }
}

final class HistoryWindow: NSObject, NSWindowDelegate, NSSearchFieldDelegate {
    typealias Request = ([String],@escaping (Data?)->Void)->Void
    let window:NSWindow
    let language,projectRoot:String
    private let request:Request
    private let closed:()->Void
    private let project:Project
    private let report:()->Void
    private let canvas=HistoryCanvas()
    private let graph=RouteList(frame:.zero)
    private let list=NSScrollView()
    private let right=NSScrollView()
    private let details=FlippedView()
    private let code=NSTextView()
    private let contextText=NSTextView()
    private let contextNotice=label("",12,.medium,caution)
    private let diff=NSScrollView()
    private let projectLabel=label("",19,.bold,ink)
    private let count=label("",12,.medium,secondary)
    private let help=label("",12,.regular,secondary)
    private let result=label("",12,.medium,secondary)
    private let title=label("",20,.semibold,ink)
    private let chip=label("",12,.semibold)
    private let search=NSSearchField()
    private let modes=NSSegmentedControl()
    private let branch=NSPopUpButton()
    private var refreshing=false
    private var ref=""
    private var mode="archive"
    private var matching=[Int]()
    private var lookups=[String]()
    private var selection:Int?
    private var reference:HistoryNode?
    private var activeComparison:Comparison?
    private var diffName:String?
    private var revision=0 {
        didSet { if !guide.isEnabled { resetGuide() } }
    }
    private var hasSwitched=false
    private var detailsWidth:CGFloat=0
    private var ready=false
    private var isClosing=false
    private lazy var refresh=Click(t("刷新","Refresh","重新整理"),symbol:"arrow.clockwise") { [weak self] in self?.reload() }
    private lazy var openReport=Click(t("离线报告","Offline report","離線報告"),symbol:"arrow.up.right.square") { [weak self] in self?.report() }
    private var guideTitle:String { t("复制协作提示词","Copy collaboration prompt","複製協作提示詞") }
    private lazy var guide=Click(guideTitle,symbol:"doc.on.doc") { [weak self] in self?.copyGuide() }
    private var checkCopy:((String)->Bool)?
    private lazy var pin=Click(t("设为基准","Set as base","設為基準"),symbol:"pin") { [weak self] in self?.mark() }
    private lazy var compare=Click(t("比较","Compare","比較"),symbol:"arrow.left.arrow.right") { [weak self] in self?.compareSelection() }
    private lazy var back=Click(t("返回","Back","返回"),symbol:"chevron.backward") { [weak self] in self?.showOverview() }
    private lazy var next=Click("",symbol:"chevron.down") { [weak self] in self?.jump(1) }
    private lazy var previous=Click("",symbol:"chevron.up") { [weak self] in self?.jump(-1) }

    private func t(_ zh:String,_ en:String,_ traditional:String)->String {
        language=="en" ? en : language=="zh-Hant" ? traditional : zh
    }
    init(project:Project,language:String,request:@escaping Request,report:@escaping ()->Void,closed:@escaping ()->Void) {
        self.project=project
        self.projectRoot=project.root
        self.language=language
        self.request=request
        self.report=report
        self.closed=closed
        let frame=NSScreen.main?.visibleFrame ?? NSRect(x:0,y:0,width:1300,height:860)
        let compact=checking && CommandLine.arguments.contains("--compact")
        let width:CGFloat=compact ? 840 : min(1190,frame.width-44)
        let height:CGFloat=compact ? 510 : min(770,frame.height-68)
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:width,height:height),
            styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        super.init()
        window.title=project.title+"  —  "+t("任务时间线","Timeline","任務時間軸")
        window.contentMinSize=NSSize(width:840,height:510)
        window.isReleasedWhenClosed=false
        window.delegate=self
        window.contentView=canvas
        window.center()
        setup()
    }
    private func setup() {
        projectLabel.stringValue=project.title
        projectLabel.toolTip=project.title
        projectLabel.lineBreakMode = .byTruncatingMiddle
        projectLabel.setAccessibilityLabel(project.title)
        modes.segmentCount=2
        modes.segmentStyle = .rounded
        modes.controlSize = .large
        modes.setLabel(t("留档版本","Versions","留檔版本"),forSegment:0)
        modes.setLabel(t("Git 分支","Git branches","Git 分支"),forSegment:1)
        modes.setImage(NSImage(systemSymbolName:"clock.arrow.circlepath",accessibilityDescription:nil),forSegment:0)
        modes.setImage(NSImage(systemSymbolName:"point.3.connected.trianglepath.dotted",accessibilityDescription:nil),forSegment:1)
        modes.selectedSegment=0
        modes.target=self
        modes.action = #selector(changeMode)
        branch.isHidden=true
        branch.target=self
        branch.action = #selector(changeRef)
        search.controlSize = .large
        search.delegate=self
        search.target=self
        search.action = #selector(enter)
        search.sendsWholeSearchString=true
        previous.toolTip=t("上一个匹配","Previous match","上一個相符項")
        next.toolTip=t("下一个匹配","Next match","下一個相符項")
        previous.imagePosition = .imageOnly
        next.imagePosition = .imageOnly
        for button in [refresh,openReport,guide] {
            button.toolTip=button.title
            button.setAccessibilityLabel(button.title)
        }
        for scroll in [list,right,diff] {
            scroll.hasVerticalScroller=true
            scroll.scrollerStyle = .overlay
            scroll.autohidesScrollers=true
            scroll.borderType = .noBorder
            scroll.backgroundColor = scroll===list ? paper : subtle
        }
        list.documentView=graph
        list.verticalLineScroll=graph.height
        graph.autoresizingMask=[.width]
        graph.setAccessibilityRole(.list)
        graph.choose={ [weak self] i in self?.select(i) }
        graph.activate={ [weak self] in self?.openFirst() }
        right.documentView=details
        right.drawsBackground=false
        for text in [code,contextText] {
            text.isEditable=false
            text.isSelectable=true
            text.isRichText=false
            text.isAutomaticLinkDetectionEnabled=false
            text.backgroundColor=paper
            text.minSize=NSSize(width:0,height:0)
            text.maxSize=NSSize(width:CGFloat.greatestFiniteMagnitude,height:CGFloat.greatestFiniteMagnitude)
            text.isVerticallyResizable=true
            text.textContainerInset=NSSize(width:12,height:14)
        }
        contextText.isHorizontallyResizable=false
        contextText.autoresizingMask=[.width]
        contextText.textContainer?.widthTracksTextView=true
        contextText.font = .systemFont(ofSize:14)
        contextText.textColor=ink
        contextText.usesFindBar=false
        contextText.isAutomaticDataDetectionEnabled=false
        contextText.isContinuousSpellCheckingEnabled=false
        contextText.allowsUndo=false
        contextNotice.isHidden=true
        code.usesFindBar=true
        code.isHorizontallyResizable=true
        code.textContainer?.containerSize=code.maxSize
        code.textContainer?.widthTracksTextView=false
        diff.hasHorizontalScroller=true
        diff.backgroundColor=paper
        diff.documentView=code
        diff.isHidden=true
        back.isHidden=true
        [projectLabel,count,modes,branch,refresh,openReport,guide,search,result,previous,next,list,help,
         title,chip,pin,compare,back,right,diff,contextNotice].forEach { canvas.addSubview($0) }
        canvas.arrange={ [weak self] size in self?.layout(size) }
        pin.isEnabled=false;compare.isEnabled=false
        next.isEnabled=false;previous.isEnabled=false
        canvas.needsLayout=true
    }
    func show() {
        if !checking {
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
        }
        canvas.layoutSubtreeIfNeeded()
        if checking && CommandLine.arguments.contains("--collaboration") { checkCollaboration();return }
        if checking && CommandLine.arguments.contains("--git") { mode="git";modes.selectedSegment=1 }
        reload()
    }
    func windowWillClose(_ notification:Notification) {
        isClosing=true
        revision+=1
        clearContext()
        closed()
    }
    private func layout(_ s:NSSize) {
        let w=s.width,h=s.height
        let x=floor(w*0.515)
        canvas.split=x
        canvas.top=72
        let gap:CGFloat=18
        let left=x+gap
        let side=w-left-gap
        func place(_ view:NSView,_ a:CGFloat,_ b:CGFloat,_ width:CGFloat,_ height:CGFloat) {
            let frame=NSRect(x:a,y:b,width:max(1,width),height:max(1,height))
            if view.frame != frame { view.frame=frame }
        }
        func buttonWidth(_ button:NSButton)->CGFloat {
            let width = (button.title as NSString).size(withAttributes:[.font:button.font!]).width
            return ceil(max(width+62,button.intrinsicContentSize.width+18))
        }
        let compact=w<1040
        for button in [refresh,openReport] {
            let position:NSControl.ImagePosition=compact ? .imageOnly:.imageLeading
            if button.imagePosition != position { button.imagePosition=position }
        }
        let rw:CGFloat=compact ? 46:buttonWidth(refresh)
        let ow:CGFloat=compact ? 46:buttonWidth(openReport)
        let gw=ceil((guideTitle as NSString).size(withAttributes:[.font:guide.font!]).width)+66
        let mw:CGFloat=language=="en" ? 255:222
        let toolbar=w-ow-rw-gw-38
        let modeX=min(x-15,toolbar-mw-12)
        place(projectLabel,20,12,modeX-32,25)
        place(count,21,40,modeX-32,19)
        place(modes,modeX,18,mw,36)
        place(refresh,toolbar,18,rw,36)
        place(openReport,toolbar+rw+6,18,ow,36)
        place(guide,w-gw-26,18,gw,36)
        search.placeholderString=(x<515 && mode=="git") ? t("查找","Find","尋找") : t("查版本、文件、任务或客户端","Find a version, file, task or client","尋找版本、檔案、任務或用戶端")
        let bw:CGFloat = mode=="git" ? min(180,x*0.32) : 0
        place(branch,14,86,bw,32)
        let sx:CGFloat=mode=="git" ? bw+22 : 16
        place(search,sx,85,x-sx-154,32)
        place(result,x-146,92,56,20)
        place(previous,x-92,86,40,30)
        place(next,x-52,86,40,30)
        place(list,0,128,x,h-165)
        place(help,18,h-29,x-36,20)
        let pw=buttonWidth(pin)
        let cw=buttonWidth(compare)
        place(chip,left,91,side-(back.isHidden ? pw+cw : buttonWidth(back))-12,22)
        place(pin,w-gap-pw-cw-6,84,pw,34)
        place(compare,w-gap-cw,84,cw,34)
        place(back,w-gap-buttonWidth(back),84,buttonWidth(back),34)
        place(title,left,125,side,30)
        place(right,left,165,side,h-178)
        let note:CGFloat=contextNotice.isHidden ? 0:26
        place(contextNotice,left,159,side,20)
        place(diff,left,167+note,side,h-183-note)
        if detailsWidth != side {
            detailsWidth=side
            if ready { buildDetails() }
        }
        if !diff.isHidden { (diff.documentView as? NSTextView)?.minSize=diff.contentSize }
        canvas.needsDisplay=true
    }
    private var selectionNode:HistoryNode? {
        guard let i=selection, graph.nodes.indices.contains(i) else { return nil }
        return graph.nodes[i]
    }
    private var refArgs:[String] { ref.isEmpty ? [] : ["--ref="+ref] }
    private func resetGuide() {
        guide.isEnabled=true
        guide.title=guideTitle
        guide.image=NSImage(systemSymbolName:"doc.on.doc",accessibilityDescription:nil)
    }
    private func writeGuide(_ text:String)->Bool {
        if checking { return checkCopy?(text)==true }
        let item=NSPasteboardItem()
        guard item.setString(text,forType:.string) else { return false }
        let board=NSPasteboard.general
        board.clearContents()
        return board.writeObjects([item])
    }
    private func copyGuide() {
        guard !isClosing,!refreshing,guide.isEnabled else { return }
        guide.isEnabled=false
        guide.title=t("正在读取…","Loading…","正在讀取…")
        let generation=revision
        request(["guide"]) { [weak self] bytes in
            guard let self,!self.isClosing,self.revision==generation else { return }
            let ok:Bool
            if let bytes,let output=try? JSONDecoder().decode(HistoryDiff.self,from:bytes),
               !output.truncated,output.notice.isEmpty,!output.text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {
                ok=self.writeGuide(output.text)
            } else { ok=false }
            self.guide.title=ok ? self.t("已复制","Copied","已複製") : self.t("复制失败","Copy failed","複製失敗")
            self.guide.image=NSImage(systemSymbolName:ok ? "checkmark":"exclamationmark.triangle",accessibilityDescription:nil)
            DispatchQueue.main.asyncAfter(deadline:.now()+2) { [weak self] in
                guard let self,self.revision==generation else { return }
                self.resetGuide()
            }
        }
    }
    func reload() {
        guard !refreshing && !isClosing else { return }
        let preserve = selection==0 ? nil : selectionNode?.id
        refreshing=true
        reference=nil
        graph.marked=nil
        branch.isHidden=mode != "git"
        modes.isEnabled=false;branch.isEnabled=false;refresh.isEnabled=false
        search.isEnabled=false
        count.stringValue=t("正在读取本地记录…","Reading local history…","正在讀取本機記錄…")
        help.stringValue=""
        graph.populate([])
        select(nil)
        guide.isEnabled=false
        let generation=revision
        canvas.needsLayout=true
        request([mode]+refArgs) { [weak self] bytes in
            guard let self, generation==self.revision,!self.isClosing else { return }
            self.refreshing=false
            self.modes.isEnabled=true;self.refresh.isEnabled=true;self.guide.isEnabled=true
            guard let bytes,let data=try? JSONDecoder().decode(HistoryData.self,from:bytes) else {
                self.count.stringValue=self.t("读取失败，请检查后台版本并刷新。","Cannot load. Check the recorder version and refresh.","讀取失敗，請檢查背景版本並重新整理。")
                self.empty()
                if checking { print("Graph load failed");exit(1) }
                return
            }
            self.present(data,preserve)
        }
    }
    private func present(_ data:HistoryData,_ preserve:String?) {
        let git=mode=="git"
        let rows=data.rows
        branch.removeAllItems()
        branch.addItem(withTitle:t("全部分支","All branches","所有分支"))
        for name in data.refs {
            let entry=NSMenuItem(title:name,action:nil,keyEquivalent:"")
            entry.representedObject=name
            branch.menu?.addItem(entry)
        }
        if !data.refs.contains(ref) { ref="" }
        branch.selectItem(at:ref.isEmpty ? 0 : ((data.refs.firstIndex(of:ref) ?? -1)+1))
        branch.isEnabled = !data.refs.isEmpty
        var stats=[String]()
        if git && data.available {
            stats.append(data.current.isEmpty ? "HEAD" : "HEAD  ·  "+data.current)
            stats.append("\(data.refs.count) "+t("个分支","branches","個分支"))
        } else if !git {
            let n=rows.reduce(0) { $0+$1.steps.count }
            let k=rows.filter { $0.state=="reverted" }.count
            stats.append("\(n) "+t("步",n==1 ? "step":"steps","步"))
            if k>0 { stats.append("\(k) "+t("个版本已回退","rolled back","個版本已回復")) }
        }
        let unit=git ? t("次提交",rows.count==1 ? "commit":"commits","次提交") : t("个节点",rows.count==1 ? "node":"nodes","個節點")
        stats.insert("\(rows.count) "+unit,at:0)
        if data.truncated { stats.append(t("部分历史","Partial history","部分歷史")) }
        count.stringValue=stats.joined(separator:"    ·    ")
        count.toolTip=count.stringValue
        help.stringValue=git ? t("本地分支  ·  未合入不代表已放弃","Local branches  ·  Unmerged does not mean abandoned","本機分支  ·  未合併不代表已放棄")
                         : t("按留档源码识别回退  ·  相同版本的步骤合并展示","Returns use exact tree matches  ·  Identical steps grouped","依留檔原始碼識別回復  ·  相同版本的步驟合併顯示")
        help.toolTip=help.stringValue
        ready=true
        graph.populate(rows)
        lookups=rows.map { $0.searchText }
        search.isEnabled = !rows.isEmpty
        if rows.isEmpty {
            empty()
            if !data.available { count.stringValue=t("没有可读取的本地 Git 仓库","No supported local Git repository","沒有可讀取的本機 Git 儲存庫") }
        } else {
            searchChanged()
            if let preserve, let i=rows.firstIndex(where:{ $0.id==preserve }),search.stringValue.isEmpty { select(i) }
            if search.stringValue.isEmpty { window.makeFirstResponder(graph) }
        }
        canvas.needsLayout=true
        if checking && checkCopy==nil { check() }
    }
    private func empty() {
        select(nil)
        help.stringValue=t("可切回留档版本查看自动记录。","Switch to Versions for recorded history.","請切回留檔版本查看自動記錄。")
    }
    @objc private func changeMode() {
        let choice=modes.selectedSegment==1 ? "git" : "archive"
        guard mode != choice,!refreshing else { return }
        mode=choice
        ref=""
        selection=nil
        search.stringValue=""
        result.stringValue=""
        reload()
    }
    @objc private func changeRef() {
        guard !refreshing else { return }
        ref=(branch.selectedItem?.representedObject as? String) ?? ""
        selection=nil
        reload()
    }
    func focusSearch() { window.makeFirstResponder(search) }
    func controlTextDidChange(_ obj: Notification) { searchChanged() }
    @objc private func enter() {
        if NSApp.currentEvent?.type == .keyDown { jump(NSApp.currentEvent?.modifierFlags.contains(.shift)==true ? -1 : 1) }
    }
    private func jump(_ step:Int) {
        guard !matching.isEmpty else { return }
        let index=matching.firstIndex(of:selection ?? -1) ?? (step>0 ? -1:0)
        select(matching[(index+step+matching.count)%matching.count])
    }
    private func searchChanged() {
        let term=search.stringValue.trimmingCharacters(in:.whitespacesAndNewlines).lowercased()
        matching=term.isEmpty ? [] : lookups.indices.filter { lookups[$0].contains(term) }
        graph.matches=Set(matching)
        previous.isEnabled=matching.count>1
        next.isEnabled=previous.isEnabled
        select(term.isEmpty ? (selection ?? 0) : matching.first)
    }
    private func select(_ i:Int?) {
        selection=i
        graph.selected=i
        if let i { graph.reveal(i) }
        if let i, let at=matching.firstIndex(of:i) { result.stringValue="\(at+1) / \(matching.count)" }
        else { result.stringValue=search.stringValue.isEmpty ? "" : "\(matching.count)" }
        result.alignment = .center
        showOverview(clearComparison:true)
    }
    private func showOverview(clearComparison:Bool=false,fromCompare:Bool=false) {
        let origin = !clearComparison && !diff.isHidden ? right.contentView.bounds.origin : .zero
        revision+=1
        clearContext()
        if clearComparison || (diffName==nil && !fromCompare) { activeComparison=nil }
        diffName=nil
        diff.isHidden=true;right.isHidden=false
        code.string=""
        pin.isHidden=false;compare.isHidden=false;back.isHidden=true
        let item=selectionNode
        pin.isEnabled=item != nil
        compare.isEnabled=reference != nil && item != nil && reference?.id != item?.id
        if let ref=reference {
            pin.title="◆ "+ref.label+"  ×"
            pin.toolTip=t("清除比较基准","Clear base","清除比較基準")
        } else {
            pin.title=t("设为基准","Set as base","設為基準")
            pin.toolTip=t("再选一个节点，即可对比两个版本。","Select a second node to compare.","再選一個節點，即可比較兩個版本。")
        }
        if let item {
            title.stringValue=item.title
            chip.stringValue=[item.label,item.state_text].joined(separator:"   ·   ")
            chip.textColor=item.tone
            if let base=reference,activeComparison != nil {
                chip.stringValue=base.label+"  →  "+item.label
                title.stringValue=t("两版之间的净变化","Changes between versions","兩版之間的淨變更")
                compare.isHidden=true;pin.isHidden=true;back.isHidden=false
            }
        } else {
            title.stringValue=refreshing ? "" : t("没有匹配的节点","No matching version","找不到相符的節點")
            chip.stringValue=""
        }
        title.toolTip=title.stringValue
        chip.toolTip=chip.stringValue
        buildDetails()
        right.contentView.scroll(to:origin)
        canvas.needsLayout=true
    }
    private func mark() {
        reference=reference==nil ? selectionNode:nil
        graph.marked=reference?.id
        showOverview(clearComparison:true)
    }
    private func compareSelection() {
        guard let selected=selectionNode,let base=reference,selected.id != base.id else { return }
        revision+=1
        let generation=revision
        compare.isEnabled=false
        request(["compare","--source",mode,"--id",selected.id,"--base",base.id]+refArgs) { [weak self] bytes in
            guard let self,self.revision==generation else { return }
            self.activeComparison=bytes.flatMap{ try? JSONDecoder().decode(Comparison.self,from:$0) }
                ?? Comparison(files:[],files_truncated:false,notice:self.failure)
            self.showOverview(fromCompare:true)
            if checking { self.checkCompared() }
        }
    }
    private var failure:String {
        t("未能加载差异，请刷新重试。","Cannot load changes. Refresh and retry.","未能載入差異，請重新整理再試。")
    }
    private func buildDetails() {
        details.subviews.forEach { $0.removeFromSuperview() }
        guard let node=selectionNode else { return }
        let width=max(200,detailsWidth-6)
        var y:CGFloat=0
        func add(_ view:NSView,_ height:CGFloat,_ margin:CGFloat=6) {
            view.frame=NSRect(x:0,y:y,width:width,height:height)
            details.addSubview(view)
            y+=height+margin
        }
        func line(_ value:String,_ size:CGFloat=13,_ color:NSColor=secondary,_ bold:Bool=false,_ margin:CGFloat=6) {
            guard !value.isEmpty else { return }
            let field=NSTextField(wrappingLabelWithString:value)
            field.font = .systemFont(ofSize:size,weight:bold ? .semibold:.regular)
            field.textColor=color
            field.isSelectable=true
            field.preferredMaxLayoutWidth=width
            let height=ceil(field.cell!.cellSize(forBounds:NSRect(x:0,y:0,width:width,height:100000)).height)
            add(field,height+2,margin)
        }
        if let comp=activeComparison,let base=reference {
            line(base.title+"  →  "+node.title,13,secondary,false,14)
            line(comp.notice,13,secondary,true)
        } else {
            var metadata=[node.time]
            if node.label != node.short { metadata.append(node.short) }
            if !node.group.isEmpty { metadata.append(node.group) }
            line(metadata.joined(separator:"    ·    "),12,secondary)
            line(node.refs.joined(separator:"   /   "),13,routes[0],true)
            if mode=="git" && !node.parents.isEmpty {
                line(t("父提交  ","Parents  ","父提交  ")+node.parents.map{String($0.prefix(8))}.joined(separator:"   "),12)
            }
            if mode=="archive" { line(node.summary,13,ink,true,8) }
            line(node.detail,13,node.tone,false,8)
            if node.boundary { line(t("本地历史在此处不完整。","Local history is incomplete here.","本機歷史在此處不完整。"),12,caution) }
        }
        let changes=activeComparison?.files ?? node.files
        let truncated=activeComparison?.files_truncated ?? node.files_truncated
        let stepsTitle=t("步骤与验证","Steps and checks","步驟與驗證")+"    \(node.steps.count)"
        var jumpToSteps:Click?
        if activeComparison==nil && changes.count>3 && !node.steps.isEmpty {
            let button=Click(stepsTitle,symbol:"arrow.down.to.line") {}
            jumpToSteps=button
            add(button,32,2)
        }
        if !changes.isEmpty || truncated {
            y+=12
            line(t("变更文件","Changed files","變更檔案")+"    \(changes.count)"+(truncated ? "+":""),14,ink,true,9)
            if truncated { line(t("部分文件未显示","Some files omitted","部分檔案未顯示"),12,caution) }
            for file in changes {
                let name=String(file.dropFirst(2))
                let hint=activeComparison==nil ? node.hints[name] ?? "" : ""
                add(HistoryFiles(file,hint:hint) { [weak self] in self?.openFile(name) },hint.isEmpty ? 42:58,4)
            }
        }
        if activeComparison==nil && !node.steps.isEmpty {
            y+=16
            let start=y
            jumpToSteps?.run={ [weak self] in self?.details.scroll(NSPoint(x:0,y:start)) }
            line(stepsTitle,14,ink,true,11)
            for step in node.steps {
                line("#\(step.n)    "+step.source+"    ·    "+step.action,13,ink,true,4)
                line(step.info,12,secondary,false,4)
                let tone=step.tone=="ok" ? tint : (step.tone=="bad" ? routes[4] : caution)
                line(step.result,12,tone,true,4)
                if mode=="archive" && !step.contextTitle.isEmpty {
                    let button=Click(step.contextTitle,symbol:"text.alignleft") { [weak self] in self?.openContext(step) }
                    button.toolTip=step.contextTitle
                    button.setAccessibilityLabel("#\(step.n)  "+step.contextTitle)
                    add(button,32,4)
                }
                y+=10
            }
        }
        details.setFrameSize(NSSize(width:width,height:y+10))
    }
    private func openFirst() {
        guard let item=selectionNode,let file=(activeComparison?.files ?? item.files).first else { return }
        openFile(String(file.dropFirst(2)))
    }
    private func clearContext() {
        guard diff.documentView===contextText else { return }
        contextText.string=""
        contextNotice.stringValue=""
        contextNotice.toolTip=nil
        contextNotice.isHidden=true
        diff.documentView=code
        diff.hasHorizontalScroller=true
    }
    private func openContext(_ step:HistoryStep) {
        guard !isClosing,mode=="archive",!step.contextTitle.isEmpty,
              selectionNode?.steps.contains(where:{$0.id==step.id})==true else { return }
        readDetail(["context","--id",step.id],heading:"#\(step.n)   "+step.contextTitle,into:contextText)
    }
    private func openFile(_ path:String) {
        guard let node=selectionNode else { return }
        var args=["patch","--source",mode,"--id",node.id,"--file="+path]+refArgs
        if activeComparison != nil,let base=reference { args+=["--base",base.id] }
        readDetail(args,heading:path,into:code)
    }
    // One lifecycle for both detail views. Only the diff renderer sees file content.
    private func readDetail(_ args:[String],heading:String,into view:NSTextView) {
        revision+=1
        clearContext()
        let generation=revision
        let patch=view===code
        diffName=patch ? heading:nil
        title.stringValue=heading
        title.toolTip=heading
        pin.isHidden=true;compare.isHidden=true;back.isHidden=false
        right.isHidden=true;diff.isHidden=false
        diff.documentView=view
        diff.hasHorizontalScroller=patch
        view.minSize=diff.contentSize
        view.setFrameSize(diff.contentSize)
        view.string=t("正在读取…","Loading…","正在讀取…")
        canvas.needsLayout=true
        request(args) { [weak self] bytes in
            guard let self,!self.isClosing,self.revision==generation else { return }
            let output=bytes.flatMap { try? JSONDecoder().decode(HistoryDiff.self,from:$0) }
            if patch {
                if let output { self.renderDiff(output) } else { self.code.string=self.failure }
            } else { self.renderContext(output) }
            view.scrollRangeToVisible(NSRange(location:0,length:0))
            self.diff.contentView.scroll(to:.zero)
            self.canvas.needsLayout=true
            if checking && patch { self.finishCheck(self.code.string.contains("diff --git")) }
        }
    }
    private func renderContext(_ output:HistoryDiff?) {
        let body=output?.text ?? ""
        let partial=output?.truncated==true ? t("仅显示部分内容","Partial content","僅顯示部分內容") : ""
        let note=[output?.notice ?? "",partial].filter{ !$0.isEmpty }.joined(separator:"  ·  ")
        contextNotice.stringValue=note
        contextNotice.toolTip=note
        contextNotice.isHidden=note.isEmpty
        contextText.string=body.isEmpty && note.isEmpty
            ? t("未能读取，请刷新重试。","Cannot load. Refresh and retry.","未能讀取，請重新整理再試。") : body
    }
    private func renderDiff(_ output:HistoryDiff) {
        let source=output.text
        let font=NSFont.monospacedSystemFont(ofSize:12.5,weight:.regular)
        let style=NSMutableParagraphStyle()
        style.lineSpacing=2
        let block=NSMutableAttributedString(string:source,attributes:[.font:font,.foregroundColor:ink,.paragraphStyle:style])
        var offset=0
        for part in source.split(separator:"\n",omittingEmptySubsequences:false) {
            let length=part.utf16.count
            let color:NSColor?
            if part.hasPrefix("@@") { color=routes[0] }
            else if part.hasPrefix("+") { color=tint }
            else if part.hasPrefix("-") { color=routes[4] }
            else { color=nil }
            if let color {
                let ns=NSRange(location:offset,length:length)
                block.addAttributes([.foregroundColor:color,.backgroundColor:color.withAlphaComponent(0.10)],range:ns)
            }
            offset+=length+1
        }
        if !output.notice.isEmpty || output.truncated {
            let note=output.truncated ? t("仅显示部分差异","Patch truncated","僅顯示部分差異") : output.notice
            block.append(NSAttributedString(string:"\n"+note,attributes:[.font:font,.foregroundColor:caution]))
        }
        code.textStorage?.setAttributedString(block)
    }

    // Each simulated CLI call owns its completion, including overlapping requests.
    private final class PendingChecks {
        var args=[String]()
        private var completions=[(Data?)->Void]()
        func send(_ arguments:[String],_ complete:@escaping (Data?)->Void) {
            args=arguments
            completions.append(complete)
        }
        func finish(_ data:Data?) {
            guard !completions.isEmpty else { exit(1) }
            let next=completions.removeFirst()
            next(data)
        }
        var isEmpty:Bool { completions.isEmpty }
    }
    // Exercise the real controls from a disposable packaged installation, without opening a URL.
    private func checkCollaboration() {
        // Mock both I/O boundaries. Even a failed test never writes to the system pasteboard.
        let pending=PendingChecks()
        var copies=[String]()
        let view=HistoryWindow(project:project,language:language,request:pending.send,report:{},closed:{})
        view.checkCopy={ copies.append($0);return true }
        view.canvas.layoutSubtreeIfNeeded()
        guard let fixture=ProcessInfo.processInfo.environment["TRAIL_UI_FIXTURE"],
              let node=try? JSONDecoder().decode(HistoryNode.self,from:Data(fixture.utf8)),
              let step=node.steps.last else { exit(1) }
        view.graph.populate([node])
        view.lookups=[node.searchText]
        view.select(0)
        view.canvas.layoutSubtreeIfNeeded()
        let buttons=view.details.subviews.compactMap{ $0 as? Click }
        guard buttons.count==2,let show=buttons.last,show.title==step.contextTitle,
              view.projectLabel.frame.width>120,view.modes.frame.maxX<view.refresh.frame.minX,
              view.openReport.frame.maxX<view.guide.frame.minX,view.guide.frame.maxX<view.canvas.bounds.width,
              pending.args.isEmpty,copies.isEmpty else { exit(1) }
        func answer(_ body:String,notice:String="",partial:Bool=false) {
            pending.finish(try? JSONSerialization.data(withJSONObject:["text":body,"notice":notice,"truncated":partial]))
        }
        let sample="  + Fixture URL https://example.invalid/\n"+String(repeating:"界面 ",count:240)+"\n"
        buttons[0].performAction()
        guard view.right.contentView.bounds.minY>0 else { exit(1) }
        show.performAction()
        guard pending.args==["context","--id",step.id] else { exit(1) }
        answer(sample,notice:"Fixture notice")
        view.canvas.layoutSubtreeIfNeeded()
        let body=view.contextText
        guard body.string==sample,view.contextNotice.stringValue=="Fixture notice",!body.isEditable,
              body.textContainer?.widthTracksTextView==true,!body.isAutomaticLinkDetectionEnabled,
              body.frame.width<=view.diff.contentSize.width+1,body.frame.height>view.diff.contentSize.height,
              !view.diff.hasHorizontalScroller,!body.usesFindBar,view.diff.documentView===body,
              body.textStorage?.attribute(.link,at:16,effectiveRange:nil)==nil,
              !view.lookups.contains(where:{$0.contains("example.invalid")}),copies.isEmpty else { exit(1) }
        view.back.performAction()
        guard body.string.isEmpty,view.contextNotice.stringValue.isEmpty,view.right.contentView.bounds.minY>0 else { exit(1) }
        show.performAction()
        view.select(0)
        answer(sample)
        guard body.string.isEmpty,view.diff.isHidden else { exit(1) }
        for scenario in 0...5 {
            view.select(0)
            view.guide.performAction()
            guard pending.args==["guide"],copies.isEmpty else { exit(1) }
            switch scenario {
            case 0:answer(" \n")
            case 1:answer(sample,notice:"Failure")
            case 2:answer(sample,partial:true)
            case 3:view.select(0);answer(sample)
            case 4:pending.finish(nil)
            default:answer(sample)
            }
        }
        guard copies==[sample] else { exit(1) }
        view.select(0)
        show.performAction()
        view.reload()
        answer(sample)
        guard pending.args==["archive"],body.string.isEmpty,view.diff.isHidden else { exit(1) }
        pending.finish(Data(("{\"rows\":["+fixture+"],\"refs\":[],\"current\":\"\",\"available\":true,\"truncated\":false}").utf8))
        guard !view.refreshing,view.guide.isEnabled,pending.isEmpty else { exit(1) }
        view.guide.performAction()
        guard pending.args==["guide"] else { exit(1) }
        view.window.close()
        answer(sample)
        guard pending.isEmpty,copies==[sample] else { exit(1) }
        print("Collaboration controls OK")
        exit(0)
    }
    private func check() {
        let flags=CommandLine.arguments
        if flags.contains("--switch") && !hasSwitched {
            hasSwitched=true
            modes.selectedSegment=1
            changeMode()
            return
        }
        if flags.contains("--check-empty") { finishCheck(graph.nodes.isEmpty);return }
        guard !graph.nodes.isEmpty else { finishCheck(false);return }
        if flags.contains("--exercise") {
            guard graph.nodes.count>=2,let first=graph.nodes.first else { finishCheck(false);return }
            search.stringValue=first.id
            searchChanged()
            guard selection==0,matching.contains(0) else { finishCheck(false);return }
            search.stringValue=""
            searchChanged()
            select(graph.nodes.count-1)
            mark()
            select(0)
            compareSelection()
            return
        }
        if let label=ProcessInfo.processInfo.environment["TRAIL_TEST_NODE"],
           let i=graph.nodes.firstIndex(where:{$0.label==label || $0.state==label}) { select(i) }
        if flags.contains("--patch") {
            guard let node=selectionNode,!node.files.isEmpty else { finishCheck(false);return }
            openFirst()
            return
        }
        finishCheck(true)
    }
    private func checkCompared() {
        guard let comp=activeComparison,!comp.files.isEmpty,comp.notice.isEmpty else { finishCheck(false);return }
        if CommandLine.arguments.contains("--patch") { openFirst() }
        else { finishCheck(true) }
    }
    private func finishCheck(_ success:Bool) {
        canvas.layoutSubtreeIfNeeded()
        let ok=success && list.contentSize.width>=370 && list.contentSize.height>250 && right.contentSize.width>=315
            && graph.frame.width>=370 && title.frame.width>=315
        if let dest=ProcessInfo.processInfo.environment["TRAIL_UI_PREVIEW"],
           let bitmap=canvas.bitmapImageRepForCachingDisplay(in:canvas.bounds) {
            canvas.cacheDisplay(in:canvas.bounds,to:bitmap)
            try? bitmap.representation(using:.png,properties:[:])?.write(to:URL(fileURLWithPath:dest),options:.withoutOverwriting)
        }
        print("Graph",mode,"nodes",graph.nodes.count,"lanes",graph.widest+1,"width",Int(graph.frame.width),
              "compared",activeComparison != nil,"patch",diffName != nil,"ok",ok)
        exit(ok ? 0:1)
    }
}
