import AppKit
import SwiftUI

struct WorkBoard: View {
    @ObservedObject var pet:PetState
    @State private var filter=""
    @State private var copied=""
    @State private var selectedID: String?
    @State private var showAll = false
    private var selectedTask: BoardTask? {
        pet.board?.groups.first { $0.id == selectedID }
    }
    private var tasks:[BoardTask] {
        let groups=(pet.board?.groups ?? []).filter { t in
            switch pet.boardScope {
            case "跨工具":return t.shared || !t.links.isEmpty
            case "近两周":return true
            default:return !t.historical
            }
        }
        if filter.isEmpty {return groups}
        return groups.filter { t in
            let words=[t.title]+t.agents.flatMap{[$0.actor,$0.client,$0.status,$0.detail,$0.question,$0.intent]}
            return (words+t.links.flatMap{[$0.reason,$0.title,$0.actor]}).contains{$0.localizedCaseInsensitiveContains(filter)}
        }
    }
    private func associationMenu(_ task: BoardTask) -> some View {
        let targets = (pet.board?.groups ?? []).filter { $0.id != task.id }
        return Menu {
            ForEach(targets) { target in
                Button("并入「"+target.title+"」") {
                    pet.refreshBoard(["action":"merge", "source":task.id, "target":target.id])
                }
            }
        } label: { Image(systemName:"link") }
        .fixedSize().menuStyle(.borderlessButton).accessibilityLabel("关联同一件事").disabled(pet.boardSync)
    }
    private func handoff(_ link: BoardLink) -> some View {
        VStack(alignment:.leading,spacing:3) {
            Text(link.reason).font(.caption).fontWeight(.semibold)
            Text(link.actor+" · "+link.title).font(.caption2)
            Text("线索 "+link.at+" · 最近回报 "+link.latest).font(.caption2)
            Text(link.detail).font(.caption).lineLimit(2)
        }.frame(maxWidth:.infinity,alignment:.leading).padding(7)
         .background(mint.opacity(0.4),in:RoundedRectangle(cornerRadius:7))
    }
    private func card(_ task: BoardTask) -> some View {
        VStack(alignment:.leading,spacing:7){
            HStack(alignment:.firstTextBaseline){
                Text(task.title).font(.system(size:15,weight:.bold)).fixedSize(horizontal:false,vertical:true)
                Spacer()
                associationMenu(task)
            }
            if task.shared {Text("已归为同一事项").font(.caption).foregroundStyle(jade)}
            ForEach(task.links.indices,id:\.self) { index in handoff(task.links[index]) }
            ForEach(task.agents){ agent in
                VStack(alignment:.leading,spacing:4){
                    HStack {
                        Text(agent.client+" · "+agent.actor).font(.system(size:11,weight:.semibold))
                        Spacer();Text(agent.at).font(.caption2)
                    }
                    Text(agent.status).font(.caption).foregroundStyle(jade)
                    if !agent.question.isEmpty {Text(agent.question).font(.system(size:12,weight:.semibold))}
                    if !agent.intent.isEmpty {Text("这轮接到的事 · "+agent.intent).font(.caption2)}
                    Text(agent.detail).font(.system(size:12)).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                    HStack{
                        if let url=URL(string:agent.url),!agent.url.isEmpty {Link("打开会话",destination:url)}
                        Button(copied==agent.reference ? "已复制" : "复制会话定位") {
                            NSPasteboard.general.clearContents();NSPasteboard.general.setString(agent.reference,forType:.string);copied=agent.reference
                        }
                    }.buttonStyle(.plain).font(.caption2).foregroundStyle(jade)
                }
            }
        }.padding(11).background(Color.white.opacity(0.72),in:RoundedRectangle(cornerRadius:12))
    }
    private func summaryRow(_ task: BoardTask) -> some View {
        Button {
            selectedID = task.id
        } label: {
            HStack(spacing:10) {
                VStack(alignment:.leading,spacing:4) {
                    Text(task.title).font(.headline).lineLimit(1)
                    if let agent = task.agents.first {
                        let status = task.urgent ? "等你答复" : agent.status
                        let preview = task.urgent ? agent.question : agent.detail
                        Text([agent.client, status, preview].filter { !$0.isEmpty }.joined(separator:" · "))
                            .font(.caption).lineLimit(1)
                    }
                }
                Spacer(minLength:4)
                Image(systemName:"chevron.right").foregroundStyle(jade)
            }.padding(10).frame(maxWidth:.infinity,alignment:.leading)
             .background(Color.white.opacity(0.72),in:RoundedRectangle(cornerRadius:10))
        }.buttonStyle(.plain)
    }
    private func scopeControls(_ board: BoardSnapshot) -> some View {
        VStack(alignment:.leading,spacing:7) {
            HStack {
                Text(board.waiting > 0 ? "\(board.waiting) 个会话等你答复" : (board.errors.isEmpty ? "眼下没人等你答复" : "已读来源里无人等答复"))
                    .font(.callout.weight(.medium))
                Spacer()
                Menu {
                    ForEach(board.sources,id:\.client) { source in
                        Text(source.client+" · "+source.latest)
                    }
                    if board.canUndo { Button("撤销归组"){pet.refreshBoard(["action":"undo"])}.disabled(pet.boardSync) }
                } label: { Text(board.readAt+" 核对") }
                .fixedSize().menuStyle(.borderlessButton).font(.caption).accessibilityLabel("查看来源时间")
            }
            Picker("范围",selection:$pet.boardScope){
                ForEach(["这两天","跨工具","近两周"],id:\.self){Text($0).tag($0)}
            }.pickerStyle(.segmented).labelsHidden()
            TextField("找事项、agent 或进展",text:$filter).textFieldStyle(.roundedBorder)
        }
    }
    var body: some View {
        ScrollViewReader { scroll in
            VStack(alignment:.leading,spacing:8) {
                HStack {
                    Button {
                        if selectedTask != nil { selectedID = nil } else { pet.showBoard(false) }
                    } label: { Image(systemName:"chevron.left") }
                    .accessibilityLabel(selectedTask == nil ? "回到小魔" : "返回事项")
                    Text(pet.readingNote ? "回来时的待答便签" : selectedTask == nil ? "手头的事" : "事项详情").font(.system(size:20,weight:.bold,design:.rounded))
                        .frame(maxWidth:.infinity,alignment:.leading)
                        .overlay(WindowDragArea().accessibilityHidden(true))
                    if selectedTask != nil || showAll {
                        Button("回到顶部") { scroll.scrollTo("workboard-top",anchor:.top) }.font(.caption)
                    }
                    if pet.boardSync { ProgressView().controlSize(.small) }
                    Button("刷新"){pet.refreshBoard()}.disabled(pet.boardSync)
                }.buttonStyle(.plain)
                if let board=pet.board, !board.errors.isEmpty {
                    Text("部分来源未刷新："+board.errors.keys.sorted().joined(separator:"、")).font(.caption).foregroundStyle(.orange).lineLimit(1)
                }
                if !pet.boardError.isEmpty {Text(pet.boardError).font(.caption).foregroundStyle(.red).lineLimit(2)}
                if !pet.readingNote, selectedTask == nil, let board=pet.board { scopeControls(board) }
                ScrollView {
                    VStack(alignment:.leading,spacing:6) {
                        Color.clear.frame(height:1).id("workboard-top")
                        if pet.readingNote {
                            if pet.noteRequests.isEmpty {
                                Text(pet.boardError.isEmpty && pet.board?.errors["Codex"] == nil
                                     ? "这批请求已全部处理。" : "Codex 进度待核。").font(.caption)
                            }
                            ForEach(pet.noteRequests) { request in
                                VStack(alignment:.leading,spacing:5) {
                                    Text(request.title).font(.headline)
                                    Text(request.question)
                                    if let url=URL(string:request.url) { Link("打开会话",destination:url) }
                                }.frame(maxWidth:.infinity,alignment:.leading).padding(8)
                            }
                        } else if let task = selectedTask {
                            card(task)
                        } else {
                            if tasks.isEmpty {
                                Text(pet.boardSync ? "正在核对进度…" : "这里暂时没有匹配的事项").font(.caption)
                            }
                            ForEach(tasks.prefix(showAll ? tasks.count : 3)) { task in summaryRow(task) }
                            if tasks.count > 3 {
                                Button(showAll ? "收起列表" : "查看其余 \(tasks.count - 3) 件") {
                                    showAll.toggle()
                                    if !showAll { scroll.scrollTo("workboard-top",anchor:.top) }
                                }.buttonStyle(.plain).font(.caption).foregroundStyle(jade).padding(.vertical,5)
                            }
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.id(selectedTask?.id ?? "list").frame(minHeight:0,maxHeight:.infinity)
            }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
             .onChange(of:pet.boardScope) { _,_ in showAll=false; scroll.scrollTo("workboard-top",anchor:.top) }
             .onChange(of:filter) { _,_ in showAll=false; scroll.scrollTo("workboard-top",anchor:.top) }
        }
    }
}
