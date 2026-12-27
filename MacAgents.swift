import Cocoa

// These are projections of already recorded steps. A name alone is never a link.
struct Participant: Decodable {
    let title, role, role_text, work, evidence, id: String
    let label, coverage: String?
}

// Preorder and depth come from the validated tree. Folding and searching only
// change this view, never the topology, receipt states or historical step numbers.
final class AgentOutline {
    private(set) var all=[HistoryNode]()
    private(set) var parent=[String:String]()
    private var counts=[String:Int]()
    private var folded=Set<String>()
    private var revealed=Set<String>()
    private var span:ClosedRange<Int>?
    private var labels=[String:String]()

    func install(_ nodes:[HistoryNode]) {
        all=nodes
        counts.removeAll();parent.removeAll();labels.removeAll()
        var stack=[String]()
        var first=Int.max,last=0
        for row in all {
            while stack.count>row.lane { stack.removeLast() }
            if let p=stack.last,stack.count==row.lane {
                parent[row.id]=p
                counts[p,default:0]+=1
            }
            labels[row.id]=row.label
            stack.append(row.id)
            if let lo=row.steps.first?.n,let hi=row.steps.last?.n {
                first=min(first,lo)
                last=max(last,hi)
            }
        }
        span=first<=last ? first...last : nil
        // Switching tabs releases the rows. Keep fold choices for the next tree.
        if !nodes.isEmpty { folded.formIntersection(counts.keys) }
        revealed.removeAll()
    }
    func branch(_ id:String)->Bool { counts[id] != nil }
    func collapsed(_ id:String)->Bool { folded.contains(id) && !revealed.contains(id) }
    func fold(_ id:String,_ value:Bool) {
        guard branch(id) else { return }
        if value { folded.insert(id) } else { folded.remove(id) }
    }
    // While searching, temporarily open only the paths needed to reach hits.
    func visible(hits:Set<String>)->[HistoryNode] {
        revealed.removeAll()
        guard !folded.isEmpty else { return all }
        for id in hits {
            var p=parent[id]
            while let key=p,revealed.insert(key).inserted { p=parent[key] }
        }
        var hiddenBelow:Int?
        return all.filter { node in
            if let depth=hiddenBelow,node.lane>depth { return false }
            hiddenBelow=collapsed(node.id) ? node.lane : nil
            return true
        }
    }
    func expandPath(to id:String) {
        var p=parent[id]
        while let key=p { folded.remove(key);p=parent[key] }
    }
    func visibleAncestor(_ id:String)->String {
        var p=parent[id],candidate=id
        while let key=p {
            if collapsed(key) { candidate=key }
            p=parent[key]
        }
        return candidate
    }
    func inset(_ node:HistoryNode,_ width:CGFloat)->CGFloat {
        10 + min(CGFloat(node.lane)*20,max(0,width*0.25-10))
    }
    func draw(_ rows:[HistoryNode],_ range:Range<Int>,_ width:CGFloat,_ height:CGFloat,
              _ selected:Int?,_ matches:Set<Int>) {
        for i in range {
            let node=rows[i], id=node.id
            let top=CGFloat(i)*height
            let left=inset(node,width),right=width-11
            let box=NSRect(x:left+0.5,y:top+4.5,width:right-left-1,height:height-9)
            let icon=AgentIcon(node.state=="related" && node.status=="patch" ? "patch" : node.state)
            let active=selected==i
            let match=matches.contains(i)
            let background=active ? focus : (match ? caution.withAlphaComponent(0.055) : paper)
            agentPanel(box,background,active ? routeColor(0) : (match ? caution : divider),active ? 1.5 : 1)
            if let count=counts[id] {
                symbol(collapsed(id) ? "chevron.right" : "chevron.down",left+14,top+23,11,secondary)
                caption(String(count),left+3,top+49,22,11,secondary,.medium,.center)
            }
            icon.paint(left+27,top+14,32)
            let x=left+70,end=right-13
            let status=node.status_text ?? node.state_text
            let badgeWidth=badge(status,end,top+23,node.tone,maxWidth:(end-x)*0.45)
            caption(node.title,x,top+23,end-x-badgeWidth-10,14,ink,.semibold)
            var relation=[node.label,node.role_text ?? node.state_text]
            if let p=parent[id],let label=labels[p] { relation.append("↑ "+label) }
            if !node.group.isEmpty { relation.append(node.group) }
            caption(relation.joined(separator:"  ·  "),x,top+43,end-x,11.5,secondary,.medium)
            let resultColor:NSColor
            switch node.check_tone {
            case "bad":resultColor=routeColor(4)
            case "ok":resultColor=routeColor(1)
            case "warn":resultColor=caution
            default:resultColor=secondary
            }
            let barWidth=min(118,(end-x)*0.31)
            if let span,let groups=node.intervals,!groups.isEmpty,barWidth>=52 {
                let track=NSRect(x:end-barWidth,y:top+60,width:barWidth,height:6)
                activity(groups,span,track,icon.color)
                caption(node.summary,x,top+63,end-x-barWidth-12,11.5,resultColor,.medium)
            } else {
                caption(node.summary,x,top+63,end-x,11.5,node.status=="dispatched" ? caution : resultColor)
            }
        }
    }
}

private func activity(_ groups:[[Int]],_ span:ClosedRange<Int>,_ rect:NSRect,_ color:NSColor) {
    let total=CGFloat(span.upperBound-span.lowerBound+1)
    let step=rect.width/total
    let gap=min(2,step*0.16)
    func mark(_ x:CGFloat,_ w:CGFloat,_ fill:NSColor) {
        fill.setFill()
        NSBezierPath(roundedRect:NSRect(x:x,y:rect.minY,width:w,height:rect.height),xRadius:2,yRadius:2).fill()
    }
    if step>=6 {
        for i in 0..<Int(total) { mark(rect.minX+CGFloat(i)*step,step-gap,divider) }
    } else { mark(rect.minX,rect.width,divider) }
    for pair in groups where pair.count==2 && span.contains(pair[0]) && span.contains(pair[1]) && pair[0]<=pair[1] {
        let x=rect.minX+CGFloat(pair[0]-span.lowerBound)*step
        if step>=6 {
            for j in 0...(pair[1]-pair[0]) { mark(x+CGFloat(j)*step,step-gap,color) }
        } else {
            mark(min(x,rect.maxX-3),max(3,CGFloat(pair[1]-pair[0]+1)*step),color)
        }
    }
}

private struct AgentIcon {
    let name:String,color:NSColor
    init(_ role:String) {
        let pair:(String,Int)
        switch role {
        case "root","main":pair=("text.bubble.fill",0)
        case "native","child":pair=("cpu",2)
        case "call":pair=("arrow.left.arrow.right",1)
        case "declared":pair=("arrowshape.turn.up.right.fill",1)
        case "reported":pair=("pencil",2)
        case "spawned":pair=("hourglass",3)
        case "patch":pair=("doc.text.magnifyingglass",0)
        case "related","candidate":pair=("doc.text.magnifyingglass",3)
        default:pair=("questionmark",3)
        }
        name=pair.0;color=routeColor(pair.1)
    }
    func paint(_ x:CGFloat,_ y:CGFloat,_ size:CGFloat) {
        color.withAlphaComponent(0.11).setFill()
        NSBezierPath(roundedRect:NSRect(x:x,y:y,width:size,height:size),xRadius:9,yRadius:9).fill()
        symbol(name,x+size/2,y+size/2,15,color)
    }
}
private func symbol(_ name:String,_ x:CGFloat,_ y:CGFloat,_ size:CGFloat,_ color:NSColor) {
    let config=NSImage.SymbolConfiguration(pointSize:size,weight:.semibold)
        .applying(.init(paletteColors:[color]))
    guard let image=NSImage(systemSymbolName:name,accessibilityDescription:nil)?.withSymbolConfiguration(config) else { return }
    let s=image.size
    image.draw(in:NSRect(x:round(x-s.width/2),y:round(y-s.height/2),width:s.width,height:s.height),
               from:.zero,operation:.sourceOver,fraction:1,respectFlipped:true,hints:nil)
}
private func agentPanel(_ rect:NSRect,_ fill:NSColor,_ stroke:NSColor,_ width:CGFloat=1) {
    let path=NSBezierPath(roundedRect:rect,xRadius:10,yRadius:10)
    fill.setFill();path.fill()
    stroke.setStroke();path.lineWidth=width;path.stroke()
}
private func caption(_ text:String,_ x:CGFloat,_ y:CGFloat,_ width:CGFloat,_ size:CGFloat,_ color:NSColor,
                     _ weight:NSFont.Weight = .regular,_ alignment:NSTextAlignment = .left) {
    guard width>3 else { return }
    let style=NSMutableParagraphStyle()
    style.lineBreakMode = .byTruncatingTail
    style.alignment=alignment
    let attributes:[NSAttributedString.Key:Any]=[.font:NSFont.systemFont(ofSize:size,weight:weight),
                                                  .foregroundColor:color,.paragraphStyle:style]
    let h=ceil((text as NSString).size(withAttributes:attributes).height)
    (text as NSString).draw(in:NSRect(x:x,y:round(y-h/2),width:width,height:h+2),withAttributes:attributes)
}
private func badgeSize(_ text:String,_ maxWidth:CGFloat)->CGFloat {
    let w=ceil((text as NSString).size(withAttributes:[.font:NSFont.systemFont(ofSize:11,weight:.semibold)]).width)
    return min(w+16,maxWidth)
}
@discardableResult private func badge(_ text:String,_ right:CGFloat,_ y:CGFloat,_ color:NSColor,maxWidth:CGFloat)->CGFloat {
    let width=badgeSize(text,maxWidth)
    guard width>12 else { return 0 }
    color.withAlphaComponent(0.10).setFill()
    NSBezierPath(roundedRect:NSRect(x:right-width,y:y-10,width:width,height:20),xRadius:7,yRadius:7).fill()
    caption(text,right-width+5,y,width-10,11,color,.semibold,.center)
    return width
}

// Work and provenance wrap independently. Keep both in reach on narrow windows.
final class ParticipantCard:NSButton {
    private let entry:Participant
    private let open:(String)->Void
    private let heading,body:NSAttributedString
    init(_ data:Participant,action:@escaping (String)->Void) {
        entry=data;open=action
        heading=NSAttributedString(string:data.title,attributes:[.font:NSFont.systemFont(ofSize:14,weight:.semibold),.foregroundColor:ink])
        let style=NSMutableParagraphStyle()
        style.lineSpacing=2
        style.paragraphSpacing=3
        let message=NSMutableAttributedString()
        func append(_ text:String,_ font:NSFont,_ color:NSColor) {
            message.append(NSAttributedString(string:text,attributes:[.font:font,.foregroundColor:color,.paragraphStyle:style]))
        }
        if let label=data.label,!label.isEmpty {
            append(label+"    ",.monospacedSystemFont(ofSize:11.5,weight:.semibold),routeColor(0))
        }
        append(data.work,.systemFont(ofSize:12.5,weight:.medium),ink)
        if !data.evidence.isEmpty {
            let warn=data.role=="unknown" || (data.role=="candidate" && data.coverage != "patch")
            append("\n"+data.evidence,.systemFont(ofSize:11.5),warn ? caution : secondary)
        }
        body=message
        super.init(frame:.zero)
        isBordered=false
        title=data.title
        toolTip=[data.label ?? "",data.title,data.role_text,data.work,data.evidence].filter{ !$0.isEmpty }.joined(separator:"\n")
        setAccessibilityLabel(toolTip)
        if data.id.isEmpty {
            isEnabled=false
            setAccessibilityRole(.staticText)
        } else {
            target=self;self.action = #selector(activate)
            focusRingType = .exterior
        }
    }
    required init?(coder:NSCoder) { fatalError() }
    @objc private func activate() { if !entry.id.isEmpty { open(entry.id) } }
    override var isFlipped:Bool { true }
    private func textWidth(_ width:CGFloat)->CGFloat { max(40,width-74) }
    private func header(at width:CGFloat)->(title:NSRect,end:CGFloat,badge:CGFloat) {
        let end=width-(entry.id.isEmpty ? 14:32)
        let chip=badgeSize(entry.role_text,min(132,(end-56)*0.48))
        let w=max(40,end-56-chip-7)
        let h=ceil(heading.boundingRect(with:NSSize(width:w,height:10000),
                                       options:[.usesLineFragmentOrigin,.usesFontLeading]).height)
        return (NSRect(x:56,y:12,width:w,height:max(18,h)),end,chip)
    }
    func height(at width:CGFloat)->CGFloat {
        header(at:width).title.maxY+17+ceil(body.boundingRect(with:NSSize(width:textWidth(width),height:10000),
                                                            options:[.usesLineFragmentOrigin,.usesFontLeading]).height)
    }
    override func draw(_ rect:NSRect) {
        let icon=AgentIcon(entry.coverage=="patch" ? "patch" : entry.role)
        agentPanel(bounds.insetBy(dx:1,dy:1),isHighlighted ? focus : paper,divider)
        icon.paint(13,13,32)
        let top=header(at:bounds.width)
        badge(entry.role_text,top.end,21,icon.color,maxWidth:top.badge)
        heading.draw(with:top.title,options:[.usesLineFragmentOrigin,.usesFontLeading])
        if !entry.id.isEmpty { symbol("chevron.right",bounds.width-17,21,11,routeColor(0)) }
        let y=top.title.maxY+5
        body.draw(with:NSRect(x:56,y:y,width:textWidth(bounds.width),height:bounds.height-y-2),
                  options:[.usesLineFragmentOrigin,.usesFontLeading])
    }
}
