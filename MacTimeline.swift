// Read-only native version and branch graph. All history access goes through the scoped CLI.
import AppKit

private struct HistoryData: Decodable {
    let rows: [HistoryNode]
    let refs: [String]
    let current: String
    let available, truncated: Bool
    let expires: Double?
    let quality: [String:TracePanel]?
}
private struct TracePanel: Decodable {
    struct Section: Decodable { let title, text:String }
    let title:String
    let sections:[Section]
}
struct LocalModelNote: Decodable {
    let value:String
    let choices:[String]
    let reported:Bool
    let manual,turn,can_turn,custom,session,can_session:Bool?
    let hint,key,inherited,anchor,scope:String?
    let count,time:Int?
    var missing:Bool { manual != true && !reported && value.isEmpty && inherited==nil }
}
struct HistoryStep: Decodable {
    let model_note:LocalModelNote?
    let n: Int
    let id, source, action, info, result, tone: String
    let context, tags, version, version_text, time, discussion: String?
    var contextTitle:String { context?.trimmingCharacters(in:.whitespacesAndNewlines) ?? "" }
}
struct HistoryNode: Decodable {
    let bulk_removed: Int?
    let id, short, label, group, title, summary, state, state_text, time, detail: String
    let refs, parents, files: [String]
    let status, tags, role_text, status_text, rollup, check_tone: String?
    let intervals: [[Int]]?
    let participants: [Participant]?
    let quality: [String]?
    let steps: [HistoryStep]
    let hints: [String:String]
    let lane: Int
    let lines: [[Int]]
    let boundary, files_truncated: Bool
    var graphState:String { state_text+(boundary ? " ⋯":"") }
    var searchText: String {
        let words = [id,label,group,title,summary,state_text,time,detail] + refs + files
        let events = steps.map { "#\($0.n) \($0.source) \($0.id) \($0.info) \($0.action) \($0.result)" }
        let people = (participants ?? []).map { [$0.label ?? "",$0.title,$0.role_text,$0.work,$0.evidence].joined(separator:" ") }
        return (words + events + people + Array(hints.values)).joined(separator:"\n").lowercased()
    }
    var tone: NSColor {
        switch status {
        case "recent":return tint
        case "dispatched":return caution
        case "ended","patch":return routeColor(0)
        case "unknown","path":return caution
        default:break
        }
        switch state {
        case "current","head":return tint
        case "reverted","side":return caution
        case "restored","merged","repeat":return routeColor(2)
        default:return secondary
        }
    }
}
// A match must be wholly explained by the node plus ONE step. In particular,
// the gap between #21 and #26 in a parent is not part of that parent's work.
private struct AgentQuery {
    var words=[String]()
    var ranges=[(Int,Int)]()
    var times=[(Int,Int)]()
    init(_ text:String) {
        for word in text.lowercased().split(whereSeparator:{$0.isWhitespace}).map(String.init) {
            let bounds=word.replacingOccurrences(of:"–",with:"-").components(separatedBy:"-")
            if (1...2).contains(bounds.count),word.hasPrefix("#"),
               let lo=Self.number(String(bounds[0].dropFirst())),
               let hi=bounds.count==1 ? lo : Self.number(String(bounds[1].dropFirst(bounds[1].hasPrefix("#") ? 1:0))) {
                ranges.append((lo,hi))
            } else if bounds.count==2,let lo=Self.minute(bounds[0]),let hi=Self.minute(bounds[1]) {
                times.append((lo,hi))
            } else { words.append(word) }
        }
    }
    static func number(_ s:String)->Int? {
        guard s.count<=19,s.utf8.allSatisfy({ (48...57).contains($0) }) else { return nil }
        return Int(s)
    }
    static func minute(_ s:String)->Int? {
        let fields=s.components(separatedBy:":")
        guard fields.count==2,(1...2).contains(fields[0].count),fields[1].count==2,
              let h=number(fields[0]),let m=number(fields[1]),h<24,m<60 else { return nil }
        return h*60+m
    }
    func within(_ stamp:String) -> Bool {
        if times.isEmpty { return true }
        guard let minute=Self.minute(String(stamp.suffix(5))) else { return false }
        return times.allSatisfy { lo,hi in lo<=hi ? lo<=minute && minute<=hi : lo<=minute || minute<=hi }
    }
    func match(_ row:HistoryNode)->String? {
        let state=row.state=="related" ? (row.role_text ?? "") : row.state_text
        let fields=[row.label,row.short,row.title,row.group,state,row.tags ?? ""]
        let node=fields.joined(separator:"\n").lowercased()
        for key in words where ["同模型","不同模型","跨模型","same-model","cross-model"].contains(key) {
            if !node.split(whereSeparator:{$0.isWhitespace}).contains(Substring(key)) { return nil }
        }
        let needed=words.filter{ !node.contains($0) }
        if ranges.isEmpty && times.isEmpty && needed.isEmpty { return "" }
        if row.steps.isEmpty && ranges.isEmpty && within(row.time) && needed.allSatisfy({row.time.contains($0)}) { return "" }
        for step in row.steps where ranges.allSatisfy({ $0.0<=step.n && step.n<=$0.1 }) {
            guard within(step.time ?? "") else { continue }
            let fields=[step.version ?? "",step.action,step.tags ?? "",step.time ?? ""]
            let detail=fields.joined(separator:"\n").lowercased()
            if needed.allSatisfy({detail.contains($0)}) { return step.id }
        }
        return nil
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
let paper = adaptive(0xFFFFFF,0x1D2431)
let subtle = adaptive(0xF6F8FC,0x181F2B)
let divider = adaptive(0xE3E8F1,0x333C4C)
let focus = adaptive(0xEAF1FF,0x223956)
func routeColor(_ lane:Int) -> NSColor { routes[lane % routes.count] }

// Draw only visible rows. Search can jump without discarding intermediate edges.
private final class RouteList: NSView {
    var height:CGFloat { agents ? 86 : 74 }
    private let small=NSFont.systemFont(ofSize:11.5,weight:.medium)
    private var stateWidth:CGFloat=0
    let outline=AgentOutline()
    var toggle:((Int,Bool?)->Void)?
    var nodes = [HistoryNode]()
    var agents = false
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
        if !agents {
            // Measure each distinct state once, including the pill's padding.
            stateWidth=Set(rows.lazy.map(\.graphState)).reduce(CGFloat(0)) {
                max($0,ceil(($1 as NSString).size(withAttributes:[.font:small]).width)+14)
            }
        }
        setFrameSize(NSSize(width:superview?.bounds.width ?? 440,height:CGFloat(rows.count)*height))
        needsDisplay = true
    }
    override func mouseDown(with event:NSEvent) {
        window?.makeFirstResponder(self)
        let point=convert(event.locationInWindow,from:nil)
        let index = Int(floor(point.y/height))
        guard nodes.indices.contains(index) else { return }
        if agents,outline.branch(nodes[index].id),point.x<=outline.inset(nodes[index],bounds.width)+27 {
            if event.clickCount==1 { toggle?(index,nil) }
            return
        }
        choose?(index)
        if event.clickCount==2 { activate?() }
    }
    override func keyDown(with event:NSEvent) {
        guard !nodes.isEmpty else { return }
        var i = selected ?? 0
        switch event.keyCode {
        case 123,124:
            guard agents else { super.keyDown(with:event);return }
            toggle?(i,event.keyCode==123)
            return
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
        if agents {
            outline.draw(nodes,start..<end,width,height,selected,matches)
            return
        }
        // On a narrow graph, compress lanes only if the state and check counts
        // would otherwise be clipped. A pinned base adds a diamond and a gap.
        let right = width-20
        let labelLimit = max(45,right-stateWidth-(marked == nil ? 0:20))
        let laneRoom = min(width*0.36-36,labelLimit-45)
        let pitch = min(19,max(1,laneRoom/CGFloat(max(1,widest))))
        func x(_ lane:Int)->CGFloat { 23+CGFloat(lane)*pitch }
        let left = min(x(widest)+22,width*0.40,labelLimit)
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
            if !node.boundary {
                color.setFill();outer.fill()
            }
            outer.stroke()
            if i==selected || marked==node.id {
                let ring=dot(radius+4)
                ring.lineWidth=2
                ring.stroke()
                bg.setFill()
                dot(2).fill()
            }
            let mono=NSFont.monospacedSystemFont(ofSize:12,weight:.semibold)
            let showSummary = !node.summary.isEmpty && !node.steps.isEmpty
            let header = y-(showSummary ? 21:12)
            let tags = y+(showSummary ? 0:13)
            let lead=text(node.label,left,header,right,mono,color)
            let time=String(node.time.suffix(11))
            let stampWidth=ceil((time as NSString).size(withAttributes:[.font:small]).width)
            let trailing=(right-lead)>stampWidth+140 ? right-stampWidth-1 : right
            text(node.title,lead,header,trailing-6,.systemFont(ofSize:14,weight:.semibold),(node.bulk_removed ?? 0) > 0 ? caution:ink)
            if trailing != right { text(time,trailing,header,right,small,secondary) }
            var pos=left
            if node.id==marked { pos=text("◆",pos,tags,right,small,color) }
            pos=text(node.graphState,pos,tags,right,small,node.tone,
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
    private let color:NSColor
    private let letter,filename,caption:NSAttributedString
    private static let arrow=NSAttributedString(string:"›",attributes:[
        .font:NSFont.systemFont(ofSize:18,weight:.medium),.foregroundColor:secondary])
    private static let truncation:NSParagraphStyle = {
        let style=NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingMiddle
        return style.copy() as! NSParagraphStyle
    }()
    init(_ item:String,hint:String,action:@escaping ()->Void) {
        let name=String(item.dropFirst(2))
        let kind=String(item.prefix(1))
        color=kind=="A" ? tint : (kind=="D" ? routes[4] : routes[0])
        // Keep immutable CoreText runs for the lifetime of the row, including sheet redraws.
        letter=NSAttributedString(string:kind,attributes:[
            .font:NSFont.monospacedSystemFont(ofSize:12,weight:.bold),.foregroundColor:color])
        filename=NSAttributedString(string:name,attributes:[
            .font:NSFont.monospacedSystemFont(ofSize:12.5,weight:.medium),.foregroundColor:ink,.paragraphStyle:Self.truncation])
        caption=NSAttributedString(string:hint,attributes:[
            .font:NSFont.systemFont(ofSize:11.5),.foregroundColor:secondary,.paragraphStyle:Self.truncation])
        actionBlock=action
        super.init(frame:.zero)
        isBordered=false
        title=name
        toolTip=[name,hint].filter{ !$0.isEmpty }.joined(separator:"\n")
        target=self
        self.action = #selector(activate)
        setAccessibilityLabel(toolTip)
        focusRingType = .exterior
    }
    required init?(coder:NSCoder) { fatalError() }
    @objc private func activate() { actionBlock?() }
    override var isFlipped:Bool { true }
    override func draw(_ dirtyRect:NSRect) {
        (isHighlighted ? focus : paper).setFill()
        let box=NSBezierPath(roundedRect:bounds.insetBy(dx:1,dy:1),xRadius:8,yRadius:8)
        box.fill()
        divider.setStroke();box.stroke()
        let cy = bounds.midY
        color.withAlphaComponent(0.11).setFill()
        NSBezierPath(roundedRect:NSRect(x:12,y:cy-11,width:22,height:22),xRadius:5,yRadius:5).fill()
        letter.draw(at:NSPoint(x:19,y:cy-7.5))
        let available=bounds.width-73
        guard available>0 else {return}
        filename.draw(in:NSRect(x:45,y:cy-(caption.length==0 ? 9:18),width:available,height:20))
        if caption.length>0 {
            caption.draw(in:NSRect(x:45,y:cy+2,width:available,height:18))
        }
        Self.arrow.draw(at:NSPoint(x:bounds.maxX-20,y:cy-13))
    }
}

final class HistoryWindow: NSObject, NSWindowDelegate, NSSearchFieldDelegate {
    typealias Request = ([String],@escaping (Data?)->Void)->Void
    let window:NSWindow
    let language,projectRoot:String
    private let request:Request
    typealias LabelWriter = (Data,@escaping (Data?)->Void)->Void
    private let saveLabel:LabelWriter?
    private let closed:()->Void
    private var project:Project
    private let report,protect,traces:()->Void
    var openDiscussion:((String)->Void)?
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
    private let qualityChoice=NSPopUpButton()
    private var quality=[String:TracePanel]()
    private var currentPanels=[TracePanel]()
    private var qualityTitle:String { t("会话诊断","Session diagnostics","會話診斷") }
    private var refreshing=false
    private var ref=""
    private var mode="archive"
    private let historyFolder:URL?
    private var agentTimer:Timer?
    private var lastMarker=""
    private var expiry:TimeInterval=0
    private var agentRequest=false
    private var stepHits=[Int:String]()
    private var versionTarget:String?
    private var requests=[ModelTarget]()
    // A completion may still be pending after AppKit has dismissed the sheet.
    private var activeForm:ModelForm?
    private var activeTarget:ModelTarget?
    private lazy var modelButton=Click("",symbol:"pencil.circle") { [weak self] in self?.chooseModel() }
    private var modelItems=[HistoryStep]()
    private var agentTarget:String?
    private var expectedAgent:String?
    private var targetY:CGFloat?
    private var tree:Bool { mode=="agents" }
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
    private lazy var upload=Click(t("上传轨迹…","Upload traces…","上傳軌跡…"),symbol:"square.and.arrow.up") { [weak self] in self?.traces() }
    private var checkCopy:((String)->Bool)?
    private lazy var pin=Click(t("设为基准","Set as base","設為基準"),symbol:"pin") { [weak self] in self?.mark() }
    private lazy var compare=Click(t("比较","Compare","比較"),symbol:"arrow.left.arrow.right") { [weak self] in self?.compareSelection() }
    private lazy var back=Click(t("返回","Back","返回"),symbol:"chevron.backward") { [weak self] in self?.showOverview() }
    private lazy var next=Click("",symbol:"chevron.down") { [weak self] in self?.jump(1) }
    private lazy var previous=Click("",symbol:"chevron.up") { [weak self] in self?.jump(-1) }

    private func t(_ zh:String,_ en:String,_ traditional:String)->String {
        language=="en" ? en : language=="zh-Hant" ? traditional : zh
    }
    init(project:Project,language:String,historyFolder:URL?=nil,request:@escaping Request,saveLabel:LabelWriter?=nil,report:@escaping ()->Void,protect:@escaping ()->Void,traces:@escaping ()->Void,closed:@escaping ()->Void) {
        self.project=project
        self.historyFolder=historyFolder
        self.projectRoot=project.root
        self.language=language
        self.request=request
        self.saveLabel=saveLabel
        self.report=report
        self.protect=protect
        self.traces=traces
        self.closed=closed
        let frame=NSScreen.main?.visibleFrame ?? NSRect(x:0,y:0,width:1300,height:860)
        let compact=checking && CommandLine.arguments.contains("--compact")
        let width:CGFloat=compact ? 840 : min(1190,frame.width-44)
        let height:CGFloat=compact ? 510 : min(770,frame.height-68)
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:width,height:height),
            styleMask:[.titled,.closable,.miniaturizable,.resizable],backing:.buffered,defer:false)
        super.init()
        window.contentMinSize=NSSize(width:840,height:510)
        window.isReleasedWhenClosed=false
        window.delegate=self
        window.contentView=canvas
        window.center()
        setup()
    }
    private func setup() {
        updateTitle(project)
        projectLabel.lineBreakMode = .byTruncatingMiddle
        modes.segmentCount=3
        modes.segmentStyle = .rounded
        modes.controlSize = .large
        modes.setLabel(t("留档版本","Versions","留檔版本"),forSegment:0)
        modes.setLabel(t("Git 分支","Git branches","Git 分支"),forSegment:1)
        modes.setLabel(t("协作树","Agents","協作樹"),forSegment:2)
        modes.setImage(NSImage(systemSymbolName:"person.3",accessibilityDescription:nil),forSegment:2)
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
        upload.isHidden=project.traceReview != true
        for button in [refresh,openReport,upload,guide] {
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
        if checking && CommandLine.arguments.contains("--legacy-scroller") { right.scrollerStyle = .legacy }
        list.documentView=graph
        list.verticalLineScroll=graph.height
        graph.autoresizingMask=[.width]
        graph.setAccessibilityRole(.list)
        graph.choose={ [weak self] i in self?.select(i) }
        graph.toggle={ [weak self] i,collapse in self?.toggleAgent(i,collapse) }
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
        [projectLabel,count,modes,branch,refresh,openReport,upload,guide,search,result,previous,next,list,help,modelButton,
         title,chip,pin,compare,back,right,diff,contextNotice].forEach { canvas.addSubview($0) }
        canvas.arrange={ [weak self] size in self?.layout(size) }
        pin.isEnabled=false;compare.isEnabled=false
        next.isEnabled=false;previous.isEnabled=false
        canvas.needsLayout=true
    }
    func updateTitle(_ current:Project) {
        guard current.name==project.name,current.root==project.root else {return}
        project=current
        window.title=project.title+"  —  "+t("任务时间线","Timeline","任務時間軸")
        projectLabel.stringValue=project.title
        projectLabel.toolTip=project.title
        projectLabel.setAccessibilityLabel(project.title)
    }
    func discardPendingReminders() {requests.removeAll()}
    func show(reminder:ModelTarget?=nil) {
        if let target=reminder {
            guard activeTarget?.identifier != target.identifier,
                  !requests.contains(where:{$0.identifier==target.identifier}) else {return}
            requests.append(target)
        }
        if !checking {
            if window.isMiniaturized { window.deminiaturize(nil) }
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
        }
        canvas.layoutSubtreeIfNeeded()
        if checking && CommandLine.arguments.contains("--collaboration") { checkCollaboration();return }
        if window.attachedSheet != nil || activeForm != nil { return }
        if reminder != nil {
            if refreshing {return}
            mode="archive";modes.selectedSegment=0;search.stringValue=""
        }
        if checking && CommandLine.arguments.contains("--git") { mode="git";modes.selectedSegment=1 }
        if checking && CommandLine.arguments.contains("--agents") { mode="agents";modes.selectedSegment=2 }
        reload()
    }
    func windowWillClose(_ notification:Notification) {
        isClosing=true
        agentTimer?.invalidate();agentTimer=nil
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
        // Keep the upload label at compact widths. AppKit includes its icon
        // and bezel in the intrinsic size, so add only the inter-button gap.
        let uw:CGFloat=upload.isHidden ? 0 : ceil(upload.intrinsicContentSize.width)+6
        let compact=w-uw<(language=="en" ? 1180:1060)
        for button in [refresh,openReport] {
            let position:NSControl.ImagePosition=compact ? .imageOnly:.imageLeading
            if button.imagePosition != position { button.imagePosition=position }
        }
        let rw:CGFloat=compact ? 46:buttonWidth(refresh)
        let ow:CGFloat=compact ? 46:buttonWidth(openReport)
        let small=w-uw<955
        let icon:NSControl.ImagePosition=small ? .imageOnly:.imageLeading
        if guide.imagePosition != icon { guide.imagePosition=icon }
        let gw:CGFloat=small ? 46 : ceil((guideTitle as NSString).size(withAttributes:[.font:guide.font!]).width)+66
        let mw:CGFloat=language=="en" ? 336:320
        let toolbar=w-ow-rw-gw-38-uw
        let modeX=min(x-15,toolbar-mw-12)
        place(projectLabel,20,12,modeX-32,25)
        place(count,21,40,modeX-32,19)
        place(modes,modeX,18,mw,36)
        place(refresh,toolbar,18,rw,36)
        place(openReport,toolbar+rw+6,18,ow,36)
        if !upload.isHidden { place(upload,w-gw-26-uw,18,uw-6,36) }
        place(guide,w-gw-26,18,gw,36)
        search.placeholderString=tree ? t("#20–26 子代理 验证失败","Try #20–26 subagent failed","#20–26 子代理 驗證失敗") : (x<515 && mode=="git") ? t("查找","Find","尋找") : (mode=="archive"
            ? t("查版本、#步骤、有提示词或有说明","Find a version, #step, Prompt or Note","尋找版本、#步驟、有提示詞或有說明")
            : t("查版本、文件、任务或客户端","Find a version, file, task or client","尋找版本、檔案、任務或用戶端"))
        let bw:CGFloat = mode=="git" ? min(180,x*0.32) : 0
        place(branch,14,86,bw,32)
        let sx:CGFloat=mode=="git" ? bw+22 : 16
        place(search,sx,85,x-sx-154,32)
        place(result,x-146,92,56,20)
        place(previous,x-92,86,40,30)
        place(next,x-52,86,40,30)
        place(list,0,128,x,h-165)
        let reminderWidth:CGFloat=modelButton.isHidden ? 0:min(x*0.48,buttonWidth(modelButton))
        place(modelButton,x-reminderWidth-8,h-36,reminderWidth,34)
        place(help,18,h-29,x-36-reminderWidth,20)
        let pw=buttonWidth(pin)
        let cw=buttonWidth(compare)
        place(chip,left,91,side-(back.isHidden ? (tree ? 0 : pw+cw) : buttonWidth(back))-12,22)
        place(pin,w-gap-pw-cw-6,84,pw,34)
        place(compare,w-gap-cw,84,cw,34)
        place(back,w-gap-buttonWidth(back),84,buttonWidth(back),34)
        place(title,left,125,side,30)
        place(right,left,165,side,h-178)
        let note:CGFloat=contextNotice.isHidden ? 0:26
        place(contextNotice,left,159,side,20)
        place(diff,left,167+note,side,h-183-note)
        // The vertical scroller can appear only after the long text has been
        // measured. Reserve its actual footprint before wrapping the fields.
        let usable=NSScrollView.contentSize(forFrameSize:right.frame.size,
            horizontalScrollerClass:nil,verticalScrollerClass:NSScroller.self,borderType:right.borderType,
            controlSize:right.verticalScroller?.controlSize ?? .regular,scrollerStyle:right.scrollerStyle).width
        if detailsWidth != usable {
            detailsWidth=usable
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
        let preserve = selection==0 && !tree ? nil : selectionNode?.id
        agentTimer?.invalidate();agentTimer=nil
        if tree { lastMarker=marker() }
        refreshing=true
        modelButton.isHidden=true
        modelItems=[]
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
    // Only a focused collaboration view stats the fixed local markers. No CLI
    // calls on idle ticks. A change during a read is caught on the next tick.
    private func marker()->String {
        guard let home=historyFolder,directPath(home) else { return "" }
        let names=["last.json","graph.json","links","candidates.json","association.json","trimmed.json","verified-results.json","milestones","model-notes.json"]
        var info=stat()
        return names.map { name -> String in
            guard lstat(home.appendingPathComponent(name).path,&info)==0 else { return "-" }
            return "\(info.st_ino).\(info.st_mtimespec.tv_sec).\(info.st_mtimespec.tv_nsec)"
        }.joined(separator:"/")
    }
    private var watching:Bool {
        tree && !refreshing && !isClosing && diff.isHidden && guide.isEnabled &&
            window.isVisible && !window.isMiniaturized && window.isKeyWindow && NSApp.isActive
    }
    private func pulse() {
        guard watching,!agentRequest else { return }
        let mark=marker()
        guard !mark.isEmpty, mark != lastMarker || (expiry>0 && Date().timeIntervalSince1970>=expiry) else { return }
        refreshAgents(mark)
    }
    private func refreshAgents(_ mark:String) {
        let generation=revision
        agentRequest=true
        request(["agents"]) { [weak self] bytes in
            guard let self else { return }
            self.agentRequest=false
            guard generation==self.revision,self.tree,!self.isClosing,self.diff.isHidden,
                  self.watching || (checking && self.checkCopy != nil),
                  let bytes,let data=try? JSONDecoder().decode(HistoryData.self,from:bytes) else { return }
            self.lastMarker=mark
            self.present(data,self.selectionNode?.id,silent:true)
        }
    }
    private func present(_ data:HistoryData,_ preserve:String?,silent:Bool=false) {
        let git=mode=="git"
        let rows=data.rows
        quality=data.quality ?? [:]
        if mode=="archive" {
            modelItems=rows.flatMap { $0.steps.reversed().filter { $0.model_note?.missing==true } }
            modelButton.title=t("待补型号","Add model","待補型號")+"  \(modelItems.count)"
        }
        modelButton.isHidden=mode != "archive" || modelItems.isEmpty || saveLabel==nil
        let top=list.contentView.bounds.minY
        let index=Int(top/graph.height)
        let anchor=graph.nodes.indices.contains(index) ? graph.nodes[index].id:nil
        let offset=right.contentView.bounds.origin
        expiry=data.expires ?? 0
        if tree && !checking && agentTimer==nil {
            let timer=Timer.scheduledTimer(withTimeInterval:4,repeats:true) { [weak self] _ in self?.pulse() }
            timer.tolerance=0.5
            agentTimer=timer
        }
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
        if tree { help.stringValue=data.current }
        help.toolTip=help.stringValue
        ready=true
        graph.agents=tree
        let keep=agentTarget ?? preserve
        if tree {
            graph.outline.install(rows)
            if let id=agentTarget { graph.outline.expandPath(to:id) }
        } else { graph.outline.install([]) }
        agentTarget=nil
        graph.populate(rows)
        lookups=tree ? [] : rows.map { $0.searchText }
        search.isEnabled = !rows.isEmpty
        let target=versionTarget
        versionTarget=nil
        if rows.isEmpty {
            empty()
            if tree { help.stringValue=t("尚无协作记录。","No collaboration records yet.","尚無協作記錄。") }
            if !data.available { count.stringValue=t("没有可读取的本地 Git 仓库","No supported local Git repository","沒有可讀取的本機 Git 儲存庫") }
        } else {
            let selected=keep.flatMap { id in rows.firstIndex(where:{ $0.id==id }) }
            if let target {
                if let i=rows.firstIndex(where:{$0.steps.contains(where:{$0.id==target})}) {
                    stepHits=[i:target]
                    matching=[];graph.matches=[]
                    previous.isEnabled=false;next.isEnabled=false
                    select(i)
                } else {
                    select(nil)
                    title.stringValue=t("原步骤已不在留档中","Original step no longer retained","原步驟已不在留檔中")
                }
            } else {
                selection=nil
                searchChanged(preferred:selected,missing:tree && keep != nil && selected==nil)
            }
            if silent {
                if let anchor,let i=graph.nodes.firstIndex(where:{$0.id==anchor}) {
                    list.contentView.scroll(to:NSPoint(x:0,y:CGFloat(i)*graph.height+top.truncatingRemainder(dividingBy:graph.height)))
                }
                if keep != nil && selectionNode?.id==keep { right.contentView.scroll(to:offset) }
            } else if search.stringValue.isEmpty { window.makeFirstResponder(graph) }
        }
        canvas.needsLayout=true
        if checking && checkCopy==nil { check() }
        else if !requests.isEmpty && !refreshing && window.attachedSheet==nil && activeForm==nil {
            if mode != "archive" {
                mode="archive";modes.selectedSegment=0;search.stringValue="";reload()
            } else { chooseModel(requests.removeFirst()) }
        }
    }
    private func empty() {
        select(nil)
        help.stringValue=t("可切回留档版本查看自动记录。","Switch to Versions for recorded history.","請切回留檔版本查看自動記錄。")
    }
    @objc private func changeMode() {
        let choice=modes.selectedSegment==2 ? "agents" : (modes.selectedSegment==1 ? "git" : "archive")
        guard mode != choice,!refreshing else { return }
        mode=choice
        stepHits.removeAll();matching.removeAll();graph.matches=[]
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
    private static func match(_ hits:[Int],from index:Int?,forward:Bool) -> Int? {
        if forward { return hits.first(where:{ $0 > (index ?? -1) }) ?? hits.first }
        return hits.last(where:{ $0 < (index ?? Int.max) }) ?? hits.last
    }
    private func jump(_ step:Int) {
        if let hit=Self.match(matching,from:selection,forward:step>0) { select(hit) }
    }
    private func toggleAgent(_ i:Int,_ collapse:Bool?) {
        guard tree,graph.nodes.indices.contains(i) else { return }
        let id=graph.nodes[i].id
        let closed=graph.outline.collapsed(id)
        if graph.outline.branch(id),collapse==nil || collapse != closed {
            if !closed { search.stringValue="" }
            graph.outline.fold(id,!closed)
            searchChanged(preferred:i)
        } else if collapse==true,let parent=graph.outline.parent[id],let p=graph.nodes.firstIndex(where:{$0.id==parent}) {
            select(p)
        } else if collapse==false,graph.nodes.indices.contains(i+1),graph.outline.parent[graph.nodes[i+1].id]==id {
            select(i+1)
        }
    }
    private func searchChanged(preferred:Int?=nil,missing:Bool=false) {
        let term=search.stringValue.trimmingCharacters(in:.whitespacesAndNewlines).lowercased()
        stepHits.removeAll()
        var preferred=preferred
        if tree {
            let current=preferred.map { graph.nodes[$0].id } ?? selectionNode?.id
            var hits=[String:String]()
            if !term.isEmpty {
                let query=AgentQuery(term)
                for row in graph.outline.all {
                    if let hit=query.match(row) { hits[row.id]=hit }
                }
            }
            graph.populate(graph.outline.visible(hits:Set(hits.keys)))
            preferred=current.flatMap { id in
                let visible=graph.outline.visibleAncestor(id)
                return graph.nodes.firstIndex(where:{$0.id==visible})
            }
            selection=nil
            matching=graph.nodes.indices.filter { i in
                guard let hit=hits[graph.nodes[i].id] else { return false }
                if !hit.isEmpty { stepHits[i]=hit }
                return true
            }
        } else if mode=="archive", term.hasPrefix("#"), let n=Int(term.dropFirst()), n>0 {
            matching=graph.nodes.indices.filter { graph.nodes[$0].steps.contains { $0.n==n } }
        } else {
            matching=term.isEmpty ? [] : lookups.indices.filter { lookups[$0].contains(term) }
        }
        graph.matches=Set(matching)
        if missing {
            select(nil)
            title.stringValue=t("所选节点已不在协作树中","Selected node no longer present","所選節點已不在協作樹中")
        } else if let preferred,term.isEmpty || matching.contains(preferred) { select(preferred) }
        else { select(term.isEmpty ? (selection ?? 0) : matching.first) }
    }
    private func select(_ i:Int?) {
        selection=i
        previous.isEnabled = !matching.isEmpty && (matching.count>1 || matching.first != i)
        next.isEnabled=previous.isEnabled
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
        currentPanels.removeAll()
        if clearComparison || (diffName==nil && !fromCompare) { activeComparison=nil }
        diffName=nil
        diff.isHidden=true;right.isHidden=false
        code.string=""
        pin.isHidden=tree;compare.isHidden=tree;back.isHidden=true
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
        right.contentView.scroll(to:clearComparison && targetY != nil ? NSPoint(x:0,y:max(0,targetY!-8)):origin)
        canvas.needsLayout=true
    }
    private func mark() {
        guard !tree else { return }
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
    private func openQuality() {
        guard !refreshing,!isClosing,mode=="archive",activeComparison==nil,let ids=selectionNode?.quality else { return }
        currentPanels=ids.compactMap { quality[$0] }
        guard !currentPanels.isEmpty else { return }
        revision+=1
        pin.isHidden=true;compare.isHidden=true;back.isHidden=false
        title.stringValue=qualityTitle
        title.toolTip=qualityTitle
        qualityChoice.removeAllItems()
        qualityChoice.addItems(withTitles:currentPanels.map { $0.title })
        qualityChoice.setAccessibilityLabel(t("任务","Task","工作"))
        qualityChoice.target=self
        qualityChoice.action = #selector(changeQuality)
        changeQuality()
        canvas.needsLayout=true
    }
    @objc private func changeQuality() {
        buildDetails()
        right.contentView.scroll(to:.zero)
    }
    private func buildDetails() {
        targetY=nil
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
        if currentPanels.indices.contains(qualityChoice.indexOfSelectedItem) {
            let panel=currentPanels[qualityChoice.indexOfSelectedItem]
            if currentPanels.count>1 { add(qualityChoice,32,12) }
            else { line(panel.title,13,secondary,true,12) }
            for section in panel.sections {
                line(section.title,14,routeColor(0),true,3)
                line(section.text,13,ink,false,15)
            }
            details.setFrameSize(NSSize(width:width,height:y+10))
            return
        }
        if let comp=activeComparison,let base=reference {
            line(base.title+"  →  "+node.title,13,secondary,false,14)
            line(comp.notice,13,secondary,true)
        } else {
            var metadata=[node.time]
            if node.label != node.short { metadata.append(node.short) }
            if !node.group.isEmpty { metadata.append(node.group) }
            line(metadata.joined(separator:"    ·    "),12,secondary)
            if mode=="archive",node.quality?.contains(where:{quality[$0] != nil})==true {
                let button=Click(qualityTitle,symbol:"list.clipboard") { [weak self] in self?.openQuality() }
                button.toolTip=t("只读留档与本机复核索引","Read-only history and local review index","唯讀留存與本機複核索引")
                add(button,32,8)
            }
            line(node.refs.joined(separator:"   /   "),13,routes[0],true)
            if mode=="archive",let people=node.participants,!people.isEmpty {
                line(node.rollup ?? "",12,secondary,false,12)
                line(t("参与者与分工","Participants and work","參與者與分工"),14,ink,true,8)
                for entry in people {
                    let card=ParticipantCard(entry) { [weak self] id in self?.openAgent(id) }
                    if !entry.id.isEmpty {
                        let label=t("查看这轮协作","Show this turn","檢視這輪協作")
                        card.toolTip=(card.toolTip ?? "")+"\n"+label+"  ·  "+entry.id
                        card.setAccessibilityHelp(label)
                    }
                    add(card,card.height(at:width),6)
                }
                y+=4
            } else if mode != "git" { line(node.summary,13,ink,true,8) }
            if mode=="git" && !node.parents.isEmpty {
                line(t("父提交  ","Parents  ","父提交  ")+node.parents.map{String($0.prefix(8))}.joined(separator:"   "),12)
            }
            line(node.detail,13,(node.bulk_removed ?? 0) > 0 ? caution:(tree ? secondary:node.tone),false,8)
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
            if project.protection != nil && mode=="archive" && activeComparison==nil {
                let button=Click(t("重点文件保护…","Protected files…","重點檔案保護…"),symbol:"shield") { [weak self] in self?.protect() }
                button.toolTip=t("选择当前磁盘上的文件。开启保护需要本人验证。",
                                 "Choose an on-disk file. Identity verification is required.",
                                 "選取目前磁碟上的檔案。啟用保護需本人驗證。")
                add(button,30,5)
            }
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
                let hit=selection.flatMap { stepHits[$0] }==step.id
                if hit && (node.steps.count>3 || !changes.isEmpty) { targetY=y }
                let stamp=tree ? "    "+String((step.time ?? "").suffix(5)):""
                line((hit ? "●  ":"")+"#\(step.n)    "+step.source+"    ·    "+step.action+stamp,13,hit ? routes[0]:ink,true,4)
                line(step.info,12,secondary,false,4)
                let tone=step.tone=="ok" ? tint : (step.tone=="bad" ? routes[4] : caution)
                line(step.result,12,tone,true,4)
                if tree,let version=step.version {
                    let state=step.version_text.map { "  ·  "+$0 } ?? ""
                    let label=t("查看版本 ","View version ","查看版本 ")+version+state
                    let button=Click(label,symbol:"arrow.right.circle") { [weak self] in self?.openVersion(step) }
                    button.setAccessibilityLabel("#\(step.n)  "+label)
                    add(button,30,4)
                }
                if mode != "git" && !step.contextTitle.isEmpty {
                    let button=Click(step.contextTitle,symbol:"text.alignleft") { [weak self] in self?.openContext(step) }
                    button.toolTip=step.contextTitle
                    button.setAccessibilityLabel("#\(step.n)  "+step.contextTitle)
                    add(button,32,4)
                }
                if mode != "git",let kind=step.discussion,openDiscussion != nil {
                    let title:String
                    switch kind {
                    case "saved":title=t("查看已关联讨论…","Linked discussion…","查看已關聯討論…")
                    case "parent":title=t("查看跨目录讨论…","Cross-folder discussion…","查看跨目錄討論…")
                    default:title=t("查看原始讨论…","Original discussion…","查看原始討論…")
                    }
                    let button=Click(title,symbol:"bubble.left.and.bubble.right") { [weak self] in self?.openDiscussion?(step.id) }
                    button.setAccessibilityLabel("#\(step.n)  "+title)
                    add(button,32,4)
                }
                if mode=="archive",saveLabel != nil,let note=step.model_note {
                    let label=note.value.isEmpty ? (note.manual==true ? t("本人说明…","Personal note…","本人說明…"):note.inherited != nil ? t("单步更正…","Override step…","單步更正…"):t("补填型号…","Add model…","補填型號…")) : t("管理补填…","Edit label…","管理補填…")
                    let button=Click(label,symbol:"pencil") { [weak self] in self?.editModel(step,note) }
                    button.setAccessibilityLabel("#\(step.n)  "+label)
                    add(button,32,4)
                }
                y+=10
            }
        }
        details.setFrameSize(NSSize(width:width,height:y+10))
    }
    private func chooseModel(_ target:ModelTarget?=nil) {
        guard !refreshing,!isClosing,window.attachedSheet==nil,activeForm==nil else {return}
        activeTarget=target
        let projectID=ModelTarget.projectKey(project)
        let step=modelItems.first { item in target?.matches(projectID,item) ?? true }
        guard let step,let note=step.model_note,
              let index=graph.nodes.firstIndex(where:{ $0.steps.contains(where:{$0.id==step.id}) }) else {
            let alert=NSAlert()
            alert.messageText=t("此提醒已失效","Reminder expired","此提醒已失效")
            alert.informativeText=t("原步骤已补齐、已移除或暂不可用。","This exact step has a label, was removed, or is unavailable.","原步驟已補齊、已移除或暫時不可用。")
            alert.beginSheetModal(for:window) { [weak self] _ in self?.nextReminder() }
            return
        }
        search.stringValue="";searchChanged()
        stepHits=[index:step.id]
        select(index)
        editModel(step,note,offerChoices:target==nil)
    }
    private func nextReminder() {
        activeForm=nil
        activeTarget=nil
        if !requests.isEmpty && !isClosing { reload() }
    }
    private func editModel(_ step:HistoryStep,_ note:LocalModelNote,offerChoices:Bool=false) {
        guard saveLabel != nil,!refreshing,!isClosing,activeForm==nil,mode=="archive",selectionNode?.steps.contains(where:{$0.id==step.id})==true else { return }
        let others=offerChoices ? modelItems: []
        let form=ModelForm(project:project.title,step:step,others:others,language:language)
        submit(form)
    }
    private func submit(_ sheet:ModelForm) {
        guard let saveLabel else {return}
        activeForm=sheet
        sheet.show(window) { [weak self] form,selected,request in
            guard let self,!self.isClosing else {return}
            guard let request else {self.nextReminder();return}
            saveLabel(request) { [weak self] data in
                guard let self,!self.isClosing else {return}
                let result=data.flatMap { try? JSONDecoder().decode([String:String].self,from:$0) }?["status"]
                if result=="saved" {
                    self.activeForm=nil
                    self.activeTarget=nil
                    if self.mode=="archive" && !self.refreshing {
                        self.versionTarget=selected.id
                        self.reload()
                    } else {self.nextReminder()}
                } else if result=="invalid" {
                    form.invalid();self.submit(form)
                } else {
                    let warning=NSAlert()
                    warning.messageText=self.t("未保存，请刷新并检查本步回执。","Not saved. Refresh and check the step receipt.","未儲存，請重新整理並檢查本步回條。")
                    warning.beginSheetModal(for:self.window) { [weak self] _ in self?.nextReminder() }
                }
            }
        }
    }
    private func openAgent(_ id:String) {
        guard mode=="archive",!refreshing,!isClosing,!id.isEmpty,
              selectionNode?.participants?.contains(where:{$0.id==id})==true else { return }
        agentTarget=id
        modes.selectedSegment=2
        changeMode()
    }
    func revealDiscussionStep(_ id:String) {
        guard !isClosing else {return}
        if refreshing {
            DispatchQueue.main.asyncAfter(deadline:.now()+0.1) { [weak self] in self?.revealDiscussionStep(id) }
            return
        }
        versionTarget=id
        modes.selectedSegment=0
        if mode=="archive" {
            search.stringValue=""
            result.stringValue=""
            reload()
        } else {changeMode()}
        window.makeKeyAndOrderFront(nil)
    }
    private func openVersion(_ step:HistoryStep) {
        guard tree,!refreshing,!isClosing,selectionNode?.steps.contains(where:{$0.id==step.id})==true else { return }
        versionTarget=step.id
        modes.selectedSegment=0
        changeMode()
    }
    private func openFirst() {
        guard currentPanels.isEmpty else { return }
        if tree,let i=selection,let item=selectionNode {
            if let step=item.steps.first(where:{$0.id==stepHits[i]}) ?? item.steps.first { openVersion(step) }
            return
        }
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
        guard !isClosing,mode != "git",!step.contextTitle.isEmpty,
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
        var protectionRequests=0
        var uploads=0
        let view=HistoryWindow(project:project,language:language,request:pending.send,report:{},protect:{ protectionRequests+=1 },traces:{ uploads+=1 },closed:{})
        var discussionRequests=[String]()
        view.openDiscussion={ discussionRequests.append($0) }
        view.checkCopy={ copies.append($0);return true }
        view.canvas.layoutSubtreeIfNeeded()
        guard let fixture=ProcessInfo.processInfo.environment["TRAIL_UI_FIXTURE"],
              let node=try? JSONDecoder().decode(HistoryNode.self,from:Data(fixture.utf8)),
              let step=node.steps.last else { exit(1) }
        for key in ["T01","T02"] {
            view.quality[key]=TracePanel(title:key,sections:[.init(title:"Evidence",text:"Details for "+key)])
        }
        view.graph.populate([node])
        view.lookups=[node.searchText]
        view.select(0)
        view.canvas.layoutSubtreeIfNeeded()
        guard let quality=view.details.subviews.compactMap({ $0 as? Click }).first,quality.title==view.qualityTitle else { exit(1) }
        quality.performAction()
        guard view.qualityChoice.numberOfItems==2,view.qualityChoice.superview===view.details,
              view.details.subviews.contains(where:{ ($0 as? NSTextField)?.stringValue=="Details for T01" }) else { exit(1) }
        view.qualityChoice.selectItem(at:1)
        view.changeQuality()
        guard view.details.subviews.contains(where:{ ($0 as? NSTextField)?.stringValue=="Details for T02" }),
              !view.details.subviews.contains(where:{ ($0 as? NSTextField)?.stringValue=="Details for T01" }),
              !view.back.isHidden,uploads==0,pending.args.isEmpty,copies.isEmpty else { exit(1) }
        view.back.performAction()
        guard view.currentPanels.isEmpty,view.qualityChoice.superview==nil,view.back.isHidden else { exit(1) }
        let buttons=Array(view.details.subviews.compactMap{ $0 as? Click }.dropFirst())
        guard buttons.count==4,discussionRequests.isEmpty,
              let show=buttons.last,show.title==step.contextTitle,
              view.projectLabel.frame.width>120,view.modes.frame.maxX<view.refresh.frame.minX,
              !view.upload.isHidden,view.openReport.frame.maxX<view.upload.frame.minX,
              view.upload.frame.maxX<view.guide.frame.minX,view.guide.frame.maxX<view.canvas.bounds.width,
              pending.args.isEmpty,copies.isEmpty else { exit(1) }
        guard let discussion=buttons.first(where:{$0.title==view.t("查看原始讨论…","Original discussion…","查看原始討論…")}) else {exit(1)}
        discussion.performAction()
        guard discussionRequests==["b"],uploads==0,pending.args.isEmpty,copies.isEmpty else {exit(1)}
        view.upload.performAction()
        guard uploads==1,pending.args.isEmpty,copies.isEmpty else { exit(1) }
        func answer(_ body:String,notice:String="",partial:Bool=false) {
            pending.finish(try? JSONSerialization.data(withJSONObject:["text":body,"notice":notice,"truncated":partial]))
        }
        // Exercise scrolling at both the compact and the standard window size.
        let sample="  + Fixture URL https://example.invalid/\n"+String(repeating:"界面 ",count:800)+"\n"
        buttons[1].performAction()
        guard protectionRequests==1,pending.args.isEmpty else { exit(1) }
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
    // Drive the real queues and AppKit sheets against an isolated, in-memory save callback.
    // No OS notifications, credentials, application activation or label writes.
    private func checkBurst() {
        // A sheet can hide most rows. Exercise the actual file renderer for the whole batch.
        let size=NSSize(width:340,height:58)
        guard let bitmap=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:Int(size.width),pixelsHigh:Int(size.height),
              bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0),
              let context=NSGraphicsContext(bitmapImageRep:bitmap) else {exit(1)}
        var paths=Set<String>()
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current=context
        for node in graph.nodes {
            for item in node.files {
                let name=String(item.dropFirst(2))
                paths.insert(name)
                let button=HistoryFiles(item,hint:node.hints[name] ?? "") {}
                button.setFrameSize(size)
                button.draw(button.bounds)
            }
        }
        NSGraphicsContext.restoreGraphicsState()
        guard paths.count==145 else {print("Unexpected rendered files",paths.count);exit(1)}
        guard let folder=historyFolder,let raw=smallText(folder.appendingPathComponent("model-reminders.json"),max:16384),
              let batch=try? JSONDecoder().decode(ModelBatch.self,from:Data(raw.utf8)) else {exit(1)}
        let key=ModelTarget.projectKey(project)
        let items=batch.rows.map { (ModelTarget(key,$0.id,$0.key),$0) }
        var throttle=ModelThrottle()
        guard let now=batch.rows.map({$0.time}).max(),items.count==8,
              throttle.take(items,now:now,since:now-3600).count==2,
              throttle.take(items,now:now+2,since:now-3600).isEmpty else {exit(1)}
        // A burst in A must not consume both slots when B has the same turn.
        var parallel=ModelThrottle()
        let row=items[0].1
        let other=String(repeating:"b",count:24)
        let earlier=ModelBatch.Row(id:row.id,key:row.key,client:row.client,role:row.role,n:row.n,time:now-120)
        let pair=items+[(ModelTarget(other,row.id,row.key),earlier)]
        guard parallel.take(pair,now:now,since:now-3600).map({$0.0.project})==[key,other],
              parallel.take(pair,now:now+301,since:now-3600).isEmpty else {exit(1)}
        for (target,row) in items {
            guard let step=modelItems.first(where:{target.matches(key,$0)}),
                  step.n==row.n,let note=step.model_note,let hint=note.hint,!hint.isEmpty else {exit(1)}
            let form=ModelForm(project:project.title,step:step,others:[],language:language)
            guard form.picker.isHidden,form.session.isHidden == (row.role=="child") else {exit(1)}
        }
        guard let first=items.first(where:{$0.1.client=="deepseek" && $0.1.role=="main"})?.0,
              let second=items.first(where:{$0.1.client=="codex" && $0.1.role=="child"})?.0,
              let third=items.first(where:{$0.1.client=="claude"})?.0 else {exit(1)}
        var finishSave:((Data?)->Void)?
        var writes=0
        let view=HistoryWindow(project:project,language:language,request:request,saveLabel:{ data,finish in
            guard let payload=try? JSONSerialization.jsonObject(with:data) as? [String:Any],
                  payload["id"] as? String==first.step,payload["value"] as? String=="deepseek-v4-pro",
                  payload["session"] as? Bool==true,payload["turn"] as? Bool==false else {exit(1)}
            writes+=1;finishSave=finish
        },report:{},protect:{},traces:{},closed:{})
        view.checkCopy={ _ in false }
        view.window.alphaValue=0
        view.window.orderBack(nil)
        let deadline=Date().addingTimeInterval(28)
        func waitFor(_ test:@escaping ()->Bool,_ action:@escaping ()->Void) {
            if Date()>deadline {print("Native burst check timed out",writes,view.requests.count);exit(1)}
            DispatchQueue.main.asyncAfter(deadline:.now()+0.06) {
                if test() {action()} else {waitFor(test,action)}
            }
        }
        func editor(_ target:ModelTarget)->ModelForm {
            guard let sheet=view.window.attachedSheet,let form=view.activeForm,
                  form.alert.window===sheet,form.picker.isHidden,form.field.stringValue.isEmpty,
                  form.session.state == .off,view.selectionNode?.steps.contains(where:{$0.id==target.step})==true else {exit(1)}
            form.field.stringValue="deepseek-v4-pro"
            guard let data=form.payload(remove:false),let body=try? JSONSerialization.jsonObject(with:data) as? [String:Any],
                  body["id"] as? String==target.step else {exit(1)}
            return form
        }
        view.show(reminder:first)
        view.show(reminder:first)
        waitFor({view.window.attachedSheet != nil}) {
            let form=editor(first)
            form.reuse.performClick(nil)
            form.session.performClick(nil)
            guard form.reuse.state == .off,form.session.state == .on else {exit(1)}
            if let dest=ProcessInfo.processInfo.environment["TRAIL_BURST_PREVIEW"],
               let content=form.alert.window.contentView {
                content.wantsLayer=true
                content.layer?.backgroundColor=NSColor.windowBackgroundColor.cgColor
                content.layoutSubtreeIfNeeded()
                if let rep=content.bitmapImageRepForCachingDisplay(in:content.bounds) {
                    content.cacheDisplay(in:content.bounds,to:rep)
                    try? rep.representation(using:.png,properties:[:])?.write(to:URL(fileURLWithPath:dest),options:.withoutOverwriting)
                }
            }
            view.show(reminder:first)
            view.show(reminder:second)
            form.alert.buttons[0].performClick(nil)
            waitFor({finishSave != nil}) {
                view.show(reminder:second)
                view.show(reminder:third)
                guard view.requests.map({$0.step})==[second.step,third.step],!view.refreshing else {exit(1)}
                finishSave?(Data(#"{"status":"saved"}"#.utf8))
                waitFor({view.window.attachedSheet != nil}) {
                    let child=editor(second)
                    guard child.session.isHidden else {exit(1)}
                    child.alert.buttons[1].performClick(nil)
                    waitFor({view.window.attachedSheet != nil && view.activeForm !== child}) {
                        let last=editor(third)
                        last.alert.buttons[1].performClick(nil)
                        waitFor({view.window.attachedSheet==nil && view.activeForm==nil}) {
                            guard writes==1,view.requests.isEmpty,!view.refreshing else {exit(1)}
                            print("Exact burst sheets OK")
                            exit(0)
                        }
                    }
                }
            }
        }
    }
    private func check() {
        let flags=CommandLine.arguments
        if flags.contains("--exercise-burst") { checkBurst();return }
        if flags.contains("--exercise-labels") {
            canvas.layoutSubtreeIfNeeded()
            guard modelItems.count>=2,!modelButton.isHidden,modelButton.frame.width>70,
                  let first=modelItems.first,let second=modelItems.last,first.id != second.id,
                  let turnID=second.model_note?.key else {print("Missing label choices",modelItems.count,modelButton.isHidden,modelButton.frame.width);exit(1)}
            let projectID=ModelTarget.projectKey(project)
            let route=ModelTarget(projectID,second.id,turnID)
            guard let decoded=ModelTarget(route.identifier),decoded.step==second.id,decoded.turn==turnID,
                  modelItems.first(where:{decoded.matches(projectID,$0)})?.id==second.id,
                  !decoded.matches(String(repeating:"a",count:24),second),
                  !ModelTarget(projectID,second.id,"0000000000").matches(projectID,second) else {exit(1)}
            let form=ModelForm(project:project.title,step:first,others:modelItems,language:language)
            form.field.stringValue="gpt-5"
            form.reuse.state = .on
            form.session.state = .on
            form.custom.state = .on
            form.picker.selectItem(at:modelItems.count-1)
            form.reset()
            guard form.field.stringValue.isEmpty,form.reuse.state == .off,form.session.state == .off,form.custom.state == .off,form.payload(remove:false)==nil else {exit(1)}
            form.field.stringValue="星河-3"
            form.custom.state = .on
            guard let customBytes=form.payload(remove:false),
                  let custom=try? JSONSerialization.jsonObject(with:customBytes) as? [String:Any],
                  custom["custom"] as? Bool == true,custom["value"] as? String=="星河-3",
                  let unknownBytes=form.payload(remove:false,unknown:true),
                  let unknown=try? JSONSerialization.jsonObject(with:unknownBytes) as? [String:Any],
                  unknown["value"] as? String=="unknown" else {exit(1)}
            form.custom.state = .off
            form.field.stringValue="deepseek-v4-pro"
            guard let bytes=form.payload(remove:false),
                  let body=try? JSONSerialization.jsonObject(with:bytes) as? [String:Any],
                  body["id"] as? String == second.id,body["turn"] as? Bool == false else {exit(1)}
            let direct=ModelForm(project:project.title,step:second,others:[],language:language)
            guard direct.picker.isHidden,direct.picker.numberOfItems==1 else {exit(1)}
            var throttle=ModelThrottle()
            let burst=(0..<100).map { i in
                let row=ModelBatch.Row(id:String(format:"%040x",i),key:String(format:"%010x",i),client:"codex",role:"main",n:i+1,time:1000)
                return (ModelTarget(projectID,row.id,row.key),row)
            }
            guard throttle.take(burst,now:1001,since:900).count==2,
                  throttle.take(burst,now:1002,since:900).isEmpty,
                  throttle.take(burst,now:1302,since:900).isEmpty else {exit(1)}
            if let dest=ProcessInfo.processInfo.environment["TRAIL_LABEL_PREVIEW"],
               let view=form.alert.window.contentView {
                form.alert.layout()
                view.wantsLayer=true
                view.layer?.backgroundColor=NSColor.windowBackgroundColor.cgColor
                view.layoutSubtreeIfNeeded()
                if let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds) {
                    view.cacheDisplay(in:view.bounds,to:bitmap)
                    try? bitmap.representation(using:.png,properties:[:])?.write(to:URL(fileURLWithPath:dest),options:.withoutOverwriting)
                }
            }
            print("Native model picker, exact target and burst checks OK")
            finishCheck(true);return
        }
        if flags.contains("--switch") && !hasSwitched {
            hasSwitched=true
            modes.selectedSegment=1
            changeMode()
            return
        }
        if flags.contains("--check-empty") { finishCheck(graph.nodes.isEmpty);return }
        guard !graph.nodes.isEmpty else { finishCheck(false);return }
        if flags.contains("--exercise-quality") {
            func fail(_ reason:String) -> Never {
                print("Session diagnostics failed",language,reason)
                exit(1)
            }
            guard let index=graph.nodes.firstIndex(where:{ $0.quality?.contains("T01")==true }) else { fail("missing T01 row") }
            guard quality["T01"] != nil else { fail("missing T01 panel") }
            select(index)
            guard let button=details.subviews.compactMap({ $0 as? Click }).first,button.title==qualityTitle else { fail("missing diagnostics button") }
            button.performAction()
            canvas.layoutSubtreeIfNeeded()
            let fields=details.subviews.compactMap { $0 as? NSTextField }
            let headings=[t("原始会话","Original session","原始對話"),t("提示词留存","Prompt capture","提示詞留存"),
                          t("调用关系","Call relationships","呼叫關係"),
                          t("验证与复测","Checks and rechecks","驗證與複測"),t("离线重放","Offline replay","離線重播"),
                          t("隐私复核","Privacy review","隱私複核")]
            guard title.stringValue==qualityTitle,!back.isHidden,pin.isHidden,compare.isHidden else { fail("wrong navigation state") }
            for heading in headings where !fields.contains(where:{ $0.stringValue==heading }) {
                fail("missing heading "+heading)
            }
            for field in fields {
                guard field.isSelectable else { fail("non-selectable field") }
                guard field.frame.maxX<=right.contentSize.width+1 else { fail("field edge \(field.frame.maxX) exceeds content width \(right.contentSize.width)") }
            }
            print("Session diagnostics OK")
            finishCheck(true)
            return
        }
        if flags.contains("--jump-agent") {
            if tree {
                finishCheck(expectedAgent != nil && selectionNode?.id==expectedAgent)
                return
            }
            guard let entry=selectionNode?.participants?.last(where:{!$0.id.isEmpty}),
                  let card=details.subviews.compactMap({ $0 as? ParticipantCard }).last(where:{ $0.isEnabled }) else {
                finishCheck(false);return
            }
            expectedAgent=entry.id
            card.performClick(nil)
            return
        }
        if tree,let query=ProcessInfo.processInfo.environment["TRAIL_TEST_QUERY"] {
            if flags.contains("--exercise-agents") {
                let count=graph.nodes.count
                guard count>2,graph.outline.branch(graph.nodes[0].id) else { finishCheck(false);return }
                graph.toggle?(0,nil)
                guard graph.nodes.count<count else { finishCheck(false);return }
                search.stringValue=query
                searchChanged()
                guard let hit=selectionNode,hit.lane>0 else { finishCheck(false);return }
                search.stringValue=""
                searchChanged()
                guard graph.nodes.count<count,selection==0 else { finishCheck(false);return }
                graph.toggle?(0,false)
                graph.toggle?(0,false)
                guard graph.nodes.count==count,selection==1 else { finishCheck(false);return }
                graph.toggle?(1,true)
                if selection==1 {
                    graph.toggle?(1,true)
                    guard selection==0 else { finishCheck(false);return }
                    graph.toggle?(1,false)
                }
                guard graph.nodes.count==count else { finishCheck(false);return }
            }
            search.stringValue=query
            searchChanged()
            guard !matching.isEmpty,selectionNode != nil else { finishCheck(false);return }
            if flags.contains("--jump-version") { openFirst();return }
        }
        if flags.contains("--exercise") {
            let hits=[1,4,8]
            guard Self.match(hits,from:3,forward:true)==4,Self.match(hits,from:3,forward:false)==1,
                  Self.match(hits,from:8,forward:true)==1,Self.match(hits,from:1,forward:false)==8,
                  graph.nodes.count>=2,let first=graph.nodes.first else { finishCheck(false);return }
            if mode=="archive",let n=first.steps.first?.n, n>0 {
                search.stringValue="#\(n)"
                searchChanged()
                guard matching==[0] else { finishCheck(false);return }
            }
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
