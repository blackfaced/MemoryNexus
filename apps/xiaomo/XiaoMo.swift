import AppKit
import SwiftUI
import Foundation

let ink = Color(red:0.11,green:0.17,blue:0.16)
let jade = Color(red:0.13,green:0.31,blue:0.27)
let paper = Color(red:0.98,green:0.96,blue:0.91)
let mint = Color(red:0.77,green:0.89,blue:0.79)

final class Worker {
    let queue = DispatchQueue(label:"XiaoMo.model")
    let script:String
    init(_ script:String="companion.py"){self.script=script}
    var process: Process?
    var input: FileHandle?
    var output: FileHandle?
    func start() throws {
        guard let root = Bundle.main.resourceURL?.appendingPathComponent("workers") else {
            throw CocoaError(.fileNoSuchFile)
        }
        let env = ProcessInfo.processInfo.environment
        let support = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/XiaoMo")
        let state = env["XIAOMO_STATE"].map { URL(fileURLWithPath:$0) } ?? support
        let python = env["XIAOMO_PYTHON"].map { URL(fileURLWithPath:$0) } ?? state.appendingPathComponent("runtime/bin/python")
        let child = Process(), stdin = Pipe(), stdout = Pipe()
        child.executableURL = python
        // Keep imports, including training subprocesses, from modifying the signed bundle.
        child.environment = env.merging(["PYTHONDONTWRITEBYTECODE":"1"]) { _,new in new }
        child.arguments = ["-B","-u",root.appendingPathComponent(script).path]
        child.currentDirectoryURL = root
        child.standardInput = stdin; child.standardOutput = stdout; child.standardError = FileHandle.nullDevice
        try child.run()
        process = child; input = stdin.fileHandleForWriting; output = stdout.fileHandleForReading
    }
    func call(_ body:[String:Any],_ completion:@escaping ([String:Any])->Void) {
        queue.async {
            var result:[String:Any]
            do {
                if self.process?.isRunning != true { try self.start() }
                guard let input=self.input, let output=self.output else { throw CocoaError(.fileReadUnknown) }
                var data=try JSONSerialization.data(withJSONObject:body); data.append(10)
                try input.write(contentsOf:data)
                var line=Data()
                // Calls are serialized, so one worker response is outstanding at a time.
                while line.last != 10 {
                    let chunk=output.availableData
                    guard !chunk.isEmpty, line.count+chunk.count<=8*1024*1024 else {throw CocoaError(.fileReadUnknown)}
                    line.append(chunk)
                }
                result=(try JSONSerialization.jsonObject(with:line) as? [String:Any]) ?? ["ok":false]
            } catch {
                if self.process?.isRunning==true { self.process?.terminate() }
                self.process=nil
                result=["ok":false,"error":"本地模型连接中断。再试一次可重新连接。"]
            }
            DispatchQueue.main.async { completion(result) }
        }
    }
}

struct BubbleVote: Equatable {
    let scene: String
    let line: String
    let impression: [String:String]

    init(_ reminder: Reminder, line:String, moment:ReminderMoment) {
        self.scene=reminder.scene;self.line=line
        impression=["id":UUID().uuidString.lowercased(),"kind":reminder.kind.rawValue,"source":reminder.source,
                    "activity":moment.activity,"period":moment.period,"topic":reminder.topic]
    }
}

private struct DesktopMoment {
    let app: String
    let inactive, keyIdle: TimeInterval
    let context: ReminderMoment
    var permitsSpeech: Bool {
        keyIdle>5 && inactive<1800 && !["com.obsproject.obs-studio","com.apple.QuickTimePlayer"].contains(app)
    }
}

final class PetState: ObservableObject {
    @Published var text="我占个桌角。你忙你的。"
    @Published var source="小魔"
    @Published var entry=""
    @Published var busy=false
    @Published var compact=false
    @Published var teaching=false
    @Published var scene=""
    @Published var taught=""
    @Published var teachError=""
    @Published private var quietMode=QuietMode(defaults:.standard)
    var quietUntil:Date? {quietMode.deadline}
    var quiet:Bool {quietMode != .active}
    var quietLabel:String {
        if let quietUntil { return "安静至 "+quietUntil.formatted(date:.omitted,time:.shortened) }
        return quiet ? "持续安静中" : "主动提醒已开启"
    }
    private var quietTimer:Timer?
    @Published var adapt = !UserDefaults.standard.bool(forKey:"baseOnly")
    var onResize:()->Void = {}
    let worker=Worker()
    let feedbackWorker=Worker("feedback.py")
    @Published var vote: BubbleVote?
    @Published var favorites: [String:[String]] = [:]
    @Published var savingLike=false
    @Published var likeError=""
    @Published var learningStatus="正在读取点赞…"
    @Published private var likedImpression: String?
    @Published var timingTotal=0
    private var policy=ReminderPolicy()
    private var preferencesLoaded=false
    var currentLiked: Bool {
        guard let id=vote?.impression["id"] else{return false}
        return id==likedImpression
    }
    private func updateFeedback(_ result: [String:Any]) {
        guard let likes=result["likes"] as? [String:[String]],let count=result["pending"] as? Int,
              let goal=result["threshold"] as? Int else { return }
        favorites=likes
        policy.counts=result["timingCounts"] as? [String:Int] ?? [:]
        timingTotal=result["timingTotal"] as? Int ?? 0
        if result["training"] as? Bool == true { learningStatus="小魔在学新口吻…" }
        else if result["retrying"] as? Bool == true { learningStatus="训练稍后自动重试" }
        else { learningStatus="下次更新口吻 · \(count)/\(goal) 个赞" }
    }
    func refreshFeedback(){
        feedbackWorker.call(["op":"status"]) { r in
            if r["ok"] as? Bool == true { self.updateFeedback(r) }
            else { self.learningStatus="点赞记录暂时读不到" }
            self.preferencesLoaded=true
            if !self.pending.isEmpty { self.tick() }
        }
    }
    func likeBubble(){
        guard let target=vote,!currentLiked,!savingLike else{return}
        savingLike=true;likeError=""
        feedbackWorker.call(["op":"like","scene":target.scene,"line":target.line,"impression":target.impression]) { r in
            self.savingLike=false
            if r["ok"] as? Bool == true {
                self.updateFeedback(r);self.likedImpression=target.impression["id"]
            }
            else if self.vote==target { self.likeError=r["error"] as? String ?? "点赞未保存，可再点一次" }
        }
    }
    var lastScene="", lastChat:[String:String]=[:]
    var lastSpoke=Date.distantPast, recent:[Date]=[], lastEvent:[String:Date]=[:]
    var previousApp="", idleSpoken=false
    let knownApps = ["com.apple.dt.Xcode":"Xcode","com.microsoft.VSCode":"代码编辑器","com.apple.FinalCut":"剪辑软件","com.blackmagic-design.DaVinciResolve":"剪辑软件","com.apple.logic10":"音频工作站","com.bambulab.bambu-studio":"切片软件","com.apple.Terminal":"终端"]
    @Published var board:BoardSnapshot?
    @Published var viewingBoard=false
    @Published var boardScope="这两天"
    @Published var boardSync=false
    @Published var boardError=""
    private var pending=[String:PendingReminder]()
    private var generating=false
    private var tracker=ReturnTracker()
    private var absence:DateInterval?
    private var noteHandled=false, pawHandled=false
    @Published private(set) var showingNote=false
    @Published private(set) var readingNote=false
    @Published private var paw=PawInvitation()
    var pawUntil:Date? {paw.deadline}
    @Published private(set) var touchingPaw=false
    private var boardEpoch=0, awaitingBoard=false, resumingReminders=false
    var noteRequests:[BoardRequest] {
        guard let absence, boardError.isEmpty else {return []}
        return board?.waitingDuring(absence) ?? []
    }
    private var lastReturn=Date.distantPast, lastSwitch=Date.distantPast
    let boardWorker=Worker("workboard.py")
    func showBoard(_ show:Bool){
        readingNote=false
        clearInteraction()
        viewingBoard=show;compact=false;teaching=false;onResize()
        if show {pending.removeAll();refreshBoard()}
    }
    private func clearInteraction(){
        if showingNote || pawUntil != nil || touchingPaw {
            showingNote=false;paw=PawInvitation();touchingPaw=false
            text="我占个桌角。你忙你的。";source="小魔"
        }
    }
    func tapInteraction(){
        if pawUntil != nil {
            if paw.accept(at:Date()) {
                touchingPaw=true;text="碰爪！";source="小魔"
            } else {
                text="我占个桌角。你忙你的。";source="小魔"
                return
            }
            DispatchQueue.main.asyncAfter(deadline:.now()+1) {
                if self.touchingPaw { self.clearInteraction() }
            }
        } else if showingNote && !noteRequests.isEmpty {
            showBoard(true);readingNote=true
        }
    }
    private func requireBoardRefresh(){
        boardEpoch+=1;awaitingBoard=true
        refreshBoard()
    }
    func refreshBoard(_ request:[String:Any]=[:]){
        guard !boardSync else{return}
        boardSync=true
        let epoch=boardEpoch
        boardWorker.call(request){ result in
            self.boardSync=false
            guard epoch==self.boardEpoch else {self.refreshBoard();return}
            do {
                guard result["ok"] as? Bool == true else {
                    self.boardUnavailable(result["error"] as? String ?? "进度同步失败");return
                }
                let snap=try JSONDecoder().decode(BoardSnapshot.self,from:JSONSerialization.data(withJSONObject:result))
                let previous=self.boardError.isEmpty ? self.board : nil
                let resuming=self.resumingReminders
                self.resumingReminders=false
                self.awaitingBoard=false
                self.board=snap;self.boardError=""
                self.pending=self.pending.filter { snap.confirms($0.value.reminder) }
                if self.showingNote {self.updateNote()}
                if self.pawUntil != nil && (snap.waiting>0 || snap.asked>0 || !snap.errors.isEmpty) {self.clearInteraction()}
                guard !self.viewingBoard && !self.quiet else { return }
                let now=Date()
                let notices=resuming ? snap.reminders(since:nil).filter{$0.kind == .waiting} : snap.reminders(since:previous)
                for notice in notices { self.enqueue(notice,at:now) }
                self.queueReturnInteractions(at:now)
                self.tick()
            } catch {self.boardUnavailable("进度回报格式异常，可刷新重试")}
        }
    }
    private func boardUnavailable(_ message:String) {
        boardError=message
        clearInteraction()
        pending=pending.filter { $0.value.reminder.kind == .idle || $0.value.reminder.kind == .appSwitch }
    }
    private func queueReturnInteractions(at now:Date) {
        guard let absence, let board else {return}
        let age=now.timeIntervalSince(absence.end)
        if age<180 && !noteRequests.isEmpty {
            let sessions=Set(noteRequests.map{"Codex:"+$0.session})
            for id in sessions where pending[id]?.reminder.kind == .waiting {pending.removeValue(forKey:id)}
            if !noteHandled {
                enqueue(Reminder(kind:.returnNote,key:"return-note",scene:"回来时的待答便签"),at:absence.end)
            }
        } else { pending.removeValue(forKey:"return-note") }
        if age<60 && !pawHandled && board.waiting==0 && board.asked==0 && board.errors.isEmpty {
            enqueue(Reminder(kind:.paw,key:"paw",scene:"回来时碰爪"),at:absence.end)
        } else {pending.removeValue(forKey:"paw")}
    }
    private func updateNote(){
        let count=noteRequests.count
        if count==0 {clearInteraction()}
        else {text="刚回来？有 \(count) 条 Codex 请求等你答复。";source="查看待答便签"}
    }
    private func enqueue(_ notice:Reminder,at now:Date) {
        if pending[notice.key]?.reminder != notice { pending[notice.key]=PendingReminder(reminder:notice,queued:now) }
    }
    private func desktopMoment(at now:Date) -> DesktopMoment? {
        guard let app=NSWorkspace.shared.frontmostApplication?.bundleIdentifier else{return nil}
        let key=CGEventSource.secondsSinceLastEventType(.combinedSessionState,eventType:.keyDown)
        let inputs:[CGEventType]=[.keyDown,.mouseMoved,.leftMouseDown,.rightMouseDown,.scrollWheel,.leftMouseDragged]
        let inactive=inputs.map{CGEventSource.secondsSinceLastEventType(.hidSystemState,eventType:$0)}.min() ?? 0
        let counts=inputs.map{CGEventSource.counterForEventType(.hidSystemState,eventType:$0)}
        if let interval=tracker.observe(now:now,idle:inactive,counts:counts) {
            lastReturn=interval.end
            if !viewingBoard && !quiet {
                clearInteraction()
                absence=interval;noteHandled=false;pawHandled=false
                pending.removeValue(forKey:"return-note");pending.removeValue(forKey:"paw")
                requireBoardRefresh()
            }
        }
        if previousApp != app {
            pending.removeValue(forKey:"app-switch")
            if !previousApp.isEmpty {
                lastSwitch=now
                if let label=knownApps[app] {
                    enqueue(Reminder(kind:.appSwitch,key:"app-switch",scene:"刚切到了"+label+"，只知道应用名称",revision:app),at:now)
                }
            }
            previousApp=app
        }
        if inactive<60 {idleSpoken=false}
        if inactive<300 || app==Bundle.main.bundleIdentifier { pending.removeValue(forKey:"idle") }
        else if !idleSpoken {
            enqueue(Reminder(kind:.idle,key:"idle",scene:"桌面空闲了一会儿"),at:now)
        }
        let activity:String
        if now.timeIntervalSince(lastReturn)<60 { activity="returning" }
        else if inactive>=300 { activity="idle" }
        else if now.timeIntervalSince(lastSwitch)<45 { activity="switching" }
        else { activity="pause" }
        return DesktopMoment(app:app,inactive:inactive,keyIdle:key,context:ReminderMoment(activity:activity,hour:Calendar.current.component(.hour,from:now)))
    }
    private func preferred(at now:Date,desktop:DesktopMoment) -> Reminder? {
        guard preferencesLoaded,desktop.permitsSpeech,!quiet,!awaitingBoard,!teaching,!viewingBoard,!busy,entry.isEmpty else{return nil}
        recent.removeAll { now.timeIntervalSince($0)>=3600 }
        pending=pending.filter { $0.value.fresh(at:now) }
        let eligible=pending.values.filter { candidate in
            let r=candidate.reminder
            if showingNote && r.kind != .waiting {return false}
            if r.kind == .paw && pending.values.contains(where:{$0.reminder.kind != .paw}) {return false}
            let trigger = r.kind == .appSwitch ? r.revision : r.key
            if let last=lastEvent[trigger], now.timeIntervalSince(last)<300,
               r.kind == .appSwitch || r.kind == .idle || r.kind == .paw { return false }
            return true
        }
        return policy.next(eligible,at:now,moment:desktop.context,sinceSpeech:now.timeIntervalSince(lastSpoke),hourlyCount:recent.count)
    }
    private func generate(_ notice:Reminder) {
        generating=true
        let before=lastSpoke
        let epoch=boardEpoch
        let request:[String:Any]
        if notice.lines.isEmpty {
            request=["op":"reply","scene":notice.scene,"mode":notice.kind == .idle ? "idle" : "react","adapt":adapt]
        } else {
            request=["op":"notice","scene":notice.scene,"lines":notice.lines,"favorites":favorites[notice.scene] ?? [],"adapt":adapt]
        }
        worker.call(request) { result in
            self.generating=false
            let now=Date()
            // Input, current task status, or the best candidate may change during inference.
            guard self.lastSpoke==before,epoch==self.boardEpoch,let desktop=self.desktopMoment(at:now),
                  self.preferred(at:now,desktop:desktop)==notice else{return}
            self.pending.removeValue(forKey:notice.key)
            let line:String
            if notice.lines.isEmpty {
                guard result["ok"] as? Bool==true,let reply=result["text"] as? String else{return}
                line=reply;self.source=result["origin"] as? String ?? "小魔";self.lastScene=notice.scene
            } else {
                let choice=result["text"] as? String
                line=choice.flatMap { notice.lines.contains($0) ? $0 : nil } ?? notice.lines[0]
                self.source="手头的事";self.lastScene=""
            }
            self.clearInteraction()
            self.text=notice.render(line)
            self.vote=BubbleVote(notice,line:line,moment:desktop.context);self.likeError=""
            self.recent.append(now);self.lastSpoke=now
            if notice.kind == .idle { self.idleSpoken=true;self.lastEvent[notice.key]=now }
            if notice.kind == .appSwitch { self.lastEvent[notice.revision]=now }
        }
    }
    func fold(){ compact.toggle(); teaching=false; viewingBoard=false; onResize() }
    func setQuiet(_ mode:QuietMode){
        quietMode=mode
        mode.save(to:.standard)
        pending.removeAll();absence=nil;clearInteraction()
        scheduleQuietExpiry()
        if !quiet {resumingReminders=true;requireBoardRefresh()}
    }
    func scheduleQuietExpiry(){
        quietTimer?.invalidate();quietTimer=nil
        guard let until=quietUntil else {return}
        if quietMode.expired(at:Date()) {setQuiet(.active);return}
        quietTimer=Timer.scheduledTimer(withTimeInterval:until.timeIntervalSinceNow,repeats:false){[weak self] _ in self?.scheduleQuietExpiry()}
    }
    func toggleModel(){adapt.toggle();UserDefaults.standard.set(!adapt,forKey:"baseOnly")}
    func send(){
        let s=entry.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !s.isEmpty,!busy else{return};entry=""
        if s.range(of:"同一件|跨工具|跨.{0,2}harness|接力|一起.{0,4}(做|忙)",options:[.regularExpression,.caseInsensitive]) != nil {
            boardScope="跨工具";showBoard(true);return
        }
        if s.range(of:"谁.{0,8}(等我|等着我|需要我|等我拍板)|手头.{0,4}事|哪些.{0,4}(任务|事项|事)|任务.{0,6}进度|进度(怎么样|如何|到哪)|做到哪|干到哪|谁在(做|忙)|agent.{0,4}在干|现在.{0,6}在忙",options:[.regularExpression,.caseInsensitive]) != nil {
            boardScope="这两天"
            showBoard(true);return
        }
        speak(s,"chat")
    }
    func speak(_ s:String,_ mode:String) {
        guard !busy else{return};clearInteraction();busy=true;lastSpoke=Date();lastScene=s;vote=nil;likeError=""
        worker.call(["op":"reply","scene":s,"mode":mode,"adapt":adapt,"previous":lastChat]){ r in
            self.busy=false
            if r["ok"] as? Bool == true, let reply=r["text"] as? String {
                self.text=reply;self.source=r["origin"] as? String ?? "小魔"
                if mode=="chat" {self.lastChat=["user":s,"pet":reply]}
            } else { self.text=r["error"] as? String ?? "模型没连上"; self.source="本地连接" }
        }
    }
    func demo(){
        let events=["导出窗口显示视频已完成，进度 100%。","录音指示灯亮着，麦克风输入电平一直停在零。","刚才没通过的测试现在全绿了。","你在回放一段字幕晚了半拍的视频。"]
        let s=events.filter{$0 != lastScene}.randomElement()!
        speak(s,"react")
    }
    func teach(){
        guard !busy else{return};teaching=true;compact=false;scene=lastScene;taught="";teachError="";onResize()
    }
    func preview(){
        guard !busy else{return};busy=true
        worker.call(["op":"draft","scene":scene,"line":taught]){ r in
            self.busy=false
            guard let key=r["key"] as? String,let exact=r["statement"] as? String else {self.teachError=r["error"] as? String ?? "预览失败";return}
            let a=NSAlert();a.messageText="把这句记进 MemoryNexus？";a.informativeText=exact;a.addButton(withTitle:"确认写入");a.addButton(withTitle:"取消")
            guard a.runModal() == .alertFirstButtonReturn else{return}
            self.busy=true
            self.worker.call(["op":"confirm","key":key]){saved in
                self.busy=false
                if saved["saved"] as? Bool == true {self.teaching=false;self.vote=nil;self.source="已读回 MemoryNexus";self.text="记住啦，下次碰上就这么说";self.onResize()}
                else {self.teachError=saved["error"] as? String ?? "写入失败"}
            }
        }
    }
    func tick(){
        let now=Date()
        if quietMode.expired(at:now) {setQuiet(.active)}
        if let until=pawUntil, now>=until {clearInteraction()}
        guard let desktop=desktopMoment(at:now),
              let notice=preferred(at:now,desktop:desktop) else{return}
        if notice.kind == .returnNote || notice.kind == .paw {
            pending.removeValue(forKey:notice.key)
            clearInteraction();vote=nil;lastScene="";likeError=""
            if notice.kind == .returnNote {
                guard !noteRequests.isEmpty else{return}
                noteHandled=true;showingNote=true;updateNote()
            } else {
                pawHandled=true;paw.offer(at:now);text="碰个爪？";source="轻点碰爪"
            }
            recent.append(now);lastSpoke=now;lastEvent[notice.key]=now
        } else if !generating { generate(notice) }
    }
}

struct Sprite:View {
    var busy:Bool
    let grid=[
        "     xx            xx      ",
        "    xppx          xppx     ",
        "    xpplx        xlppx     ",
        "    xplllxxxxxxxxllplx     ",
        "    xllllllllllllllllx     ",
        "   xlllllkkkkkkkklllllx    ",
        "  xlllkkkkkkkkkkkkkklllx   ",
        "  xllkkkkkkkkkkkkkkkkllx   ",
        "  xllkkkeekkkkkkeekkkllx   ",
        "  xllkkkeekkkkkkeekkkllx   ",
        "  xllkkrrkkknnkkkrrkkllx   ",
        "   xllkkkkkkkkkkkkkkllx    ",
        "    xxllllllllllllllxx     ",
        "      xllllddddllllx    xx ",
        "     xllllldddllllllx  xllx",
        "     xllllllllllllllxxxxllx",
        "     xllllxxxkkxxxlllllllx ",
        "      xxxxx      xxxxxxxx  "]
    let palette:[Character:Color]=["x":ink,"p":Color(red:0.99,green:0.58,blue:0.56),"l":Color(red:0.48,green:0.51,blue:0.65),"k":Color(red:0.21,green:0.23,blue:0.32),"e":Color(red:0.84,green:0.99,blue:0.64),"r":Color(red:0.78,green:0.49,blue:0.54),"n":paper,"d":Color(red:0.75,green:0.73,blue:0.82)]
    var body:some View{
        TimelineView(.periodic(from:.now,by:0.35)){ctx in
            Canvas{g,size in
                let phase=Int(ctx.date.timeIntervalSince1970/0.35)
                let unit=floor(min(size.width/29,size.height/21)),ox=(size.width-unit*27)/2,oy=(size.height-unit*18)/2
                let shadow=CGRect(x:ox+unit*4,y:oy+unit*17.8,width:unit*20,height:unit*1.1)
                g.fill(Path(ellipseIn:shadow),with:.color(ink.opacity(0.12)))
                for (y,row) in grid.enumerated(){ for (x,c) in row.enumerated(){
                    guard var color=palette[c] else{continue}
                    if c=="e" && ((phase%12==0 && y==8) || (busy && phase%3==0 && y==8)){color=palette["k"]!}
                    let bob = phase%6<3 ? 0.0:unit*0.20
                    g.fill(Path(CGRect(x:ox+CGFloat(x)*unit,y:oy+CGFloat(y)*unit+bob,width:unit+0.15,height:unit+0.15)),with:.color(color))
                }}
            }
        }.accessibilityLabel("眨眼的小魔")
    }
}

struct PetView:View {
    @ObservedObject var pet:PetState
    @FocusState var focus:Bool
    private var interactive:Bool { pet.showingNote || pet.pawUntil != nil || pet.touchingPaw }
    private var clickHint:String? {
        if pet.showingNote {return "查看这批待答请求"}
        return pet.pawUntil != nil ? "点一下碰爪" : nil
    }
    private var sprite:some View {
        Sprite(busy:pet.busy)
            .overlay(alignment:.topTrailing) {
                if pet.pawUntil != nil || pet.touchingPaw {
                    Image(systemName:"pawprint.fill").foregroundStyle(jade)
                        .rotationEffect(.degrees(pet.touchingPaw ? 20 : -20))
                        .scaleEffect(pet.touchingPaw ? 1.45 : 1)
                        .animation(.easeInOut(duration:0.2),value:pet.touchingPaw)
                }
            }
    }
    @ViewBuilder private var quietActions:some View {
        Text(pet.quietLabel)
        if pet.quiet {Button("恢复主动提醒"){pet.setQuiet(.active)}}
        Button("安静 30 分钟"){pet.setQuiet(.until(Date().addingTimeInterval(1800)))}
        Button("持续安静"){pet.setQuiet(.indefinite)}
    }
    private var likeButton: some View {
        Button(action:pet.likeBubble) {
            Image(systemName: pet.currentLiked ? "hand.thumbsup.fill" : "hand.thumbsup")
                .font(.system(size:14,weight:.semibold)).foregroundStyle(pet.likeError.isEmpty ? jade : .red)
                .frame(width:25,height:25)
        }.buttonStyle(.plain).disabled(pet.savingLike || pet.currentLiked)
         .accessibilityLabel(pet.currentLiked ? "这次已赞" : "这句喜欢，提醒也来得正好")
         .help(pet.likeError.isEmpty ? "点赞记住这句话和这次时机。"+pet.learningStatus : pet.likeError)
    }
    func chip(_ title:String,_ symbol:String,_ action:@escaping()->Void)->some View {
        Button(action:action){Label(title,systemImage:symbol).font(.system(size:11,weight:.medium)).padding(.horizontal,9).padding(.vertical,6).background(ink.opacity(0.055),in:Capsule())}.buttonStyle(.plain)
    }
    var body:some View{
        VStack(alignment:.leading,spacing:10){
            if pet.viewingBoard { WorkBoard(pet:pet) } else if pet.compact {
                ZStack(alignment:.topTrailing) {
                    Button(action:interactive ? pet.tapInteraction : pet.fold){
                    VStack(spacing:0){sprite.frame(width:95,height:64)
                        Text(pet.busy ? "想一想…" : pet.text).lineLimit(2).multilineTextAlignment(.center).font(.system(size:12,weight:.semibold)).frame(maxWidth:.infinity)}
                    }.buttonStyle(.plain).help(clickHint ?? "拖动小魔，点一下展开")
                     .overlay(WindowDragArea(onClick:interactive ? pet.tapInteraction : pet.fold,clickHint:clickHint).accessibilityHidden(true))
                    if pet.vote != nil { likeButton }
                }
            } else {
                HStack{
                    HStack {
                        Circle().fill(pet.quiet ? Color.gray : jade).frame(width:7,height:7)
                        Text("小魔").font(.system(size:17,weight:.bold,design:.rounded))
                        Spacer(minLength:0)
                    }.overlay(WindowDragArea().accessibilityHidden(true))
                    Button(action:{pet.showBoard(true)}){Label("手头的事",systemImage:"list.bullet.rectangle")}.font(.system(size:11)).accessibilityLabel("手头的事")
                    Menu { quietActions } label: {
                        if let until=pet.quietUntil {
                            Label(until.formatted(date:.omitted,time:.shortened),systemImage:"bell.slash.fill")
                        } else {Image(systemName:pet.quiet ? "bell.slash.fill":"bell")}
                    }.fixedSize().menuStyle(.borderlessButton).help(pet.quietLabel).accessibilityLabel(pet.quietLabel)
                    Button(action:pet.fold){Image(systemName:"arrow.down.right.and.arrow.up.left")}.help("收成小桌宠").accessibilityLabel("收起")
                }.buttonStyle(.plain)
                if pet.teaching {
                    Text("教小魔一句").font(.system(size:21,weight:.bold,design:.rounded))
                    Text("碰到什么情况？").font(.caption)
                    TextField("例如：录音电平一直是零",text:$pet.scene).textFieldStyle(.roundedBorder)
                    Text("你想听小魔怎么说？").font(.caption)
                    TextField("写一句自己的话",text:$pet.taught).textFieldStyle(.roundedBorder).onSubmit(pet.preview)
                    if !pet.teachError.isEmpty {Text(pet.teachError).font(.caption).foregroundStyle(.red)}
                    HStack{chip("返回","chevron.left"){pet.teaching=false;pet.onResize()};Spacer();chip("预览记忆","book"){pet.preview()}.disabled(pet.busy)}
                } else {
                    ZStack(alignment:.bottomLeading){
                        RoundedRectangle(cornerRadius:16).fill(mint)
                        HStack(alignment:.bottom,spacing:0){sprite.frame(width:112,height:82)
                            .overlay(WindowDragArea().accessibilityHidden(true))
                            VStack(alignment:.leading,spacing:3){
                                if interactive {
                                    Button(pet.text,action:pet.tapInteraction).buttonStyle(.plain)
                                        .font(.system(size:15,weight:.semibold,design:.rounded)).lineLimit(3)
                                } else {
                                    Text(pet.busy ? "想一想…" : pet.text).font(.system(size:15,weight:.semibold,design:.rounded)).lineLimit(3)
                                }
                                HStack(spacing:3) {
                                    Text(pet.likeError.isEmpty ? pet.source : "点赞未保存，点一下重试").font(.system(size:9,weight:.medium)).lineLimit(1)
                                    if pet.vote != nil { likeButton }
                                }.foregroundStyle(ink.opacity(0.78))
                            }.padding(.trailing,10).frame(maxHeight:.infinity,alignment:.center)
                        }
                    }.frame(height:90)
                     .overlay {
                         if interactive {WindowDragArea(onClick:pet.tapInteraction,clickHint:clickHint).accessibilityHidden(true)}
                     }
                    if !pet.lastScene.isEmpty { Text(pet.lastScene).font(.system(size:11)).lineLimit(2).foregroundStyle(ink.opacity(0.7)) }
                    HStack{
                        TextField("跟小魔说句话…",text:$pet.entry).onSubmit{pet.send()}.textFieldStyle(.plain).focused($focus)
                        Button(action:pet.send){Image(systemName:"arrow.up.circle.fill").font(.system(size:23)).foregroundStyle(jade)}.buttonStyle(.plain).accessibilityLabel("发送").disabled(pet.busy || pet.entry.trimmingCharacters(in:.whitespaces).isEmpty)
                    }.padding(9).background(Color.white.opacity(0.8),in:RoundedRectangle(cornerRadius:10))
                    HStack(spacing:5){chip("试个场景","play.fill",pet.demo);chip("教一句","pencil",pet.teach);Spacer()
                        Menu{Text(pet.learningStatus)
                            Text("已记住 \(pet.timingTotal) 次合适的提醒时机")
                            Button(pet.adapt ? "改用原始底座":"使用个人口吻",action:pet.toggleModel)
                            quietActions
                            Divider();Button("退出小魔"){NSApp.terminate(nil)}
                        }label:{Image(systemName:"ellipsis.circle")}.menuStyle(.borderlessButton).fixedSize().accessibilityLabel("更多")
                    }.disabled(pet.busy)
                }
            }
        }.padding(pet.compact ? 8:15).foregroundStyle(ink).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:pet.compact ? .center:.topLeading)
        .background(paper,in:RoundedRectangle(cornerRadius:pet.compact ? 24:20)).overlay(RoundedRectangle(cornerRadius:pet.compact ? 24:20).strokeBorder(ink.opacity(0.13),lineWidth:1))
        .preferredColorScheme(.light)
    }
}

final class PetWindow:NSWindow {
    override var canBecomeKey:Bool{true}
    override var canBecomeMain:Bool{true}

    private func screenID(_ screen:NSScreen) -> String? {
        guard let number=screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber,
              let uuid=CGDisplayCreateUUIDFromDisplayID(number.uint32Value)?.takeRetainedValue() else { return nil }
        return CFUUIDCreateString(nil,uuid) as String
    }

    // Keep the lower-right corner as the anchor when the compact pet or task board changes size.
    func place(size:NSSize) {
        let saved=UserDefaults.standard.dictionary(forKey:"petPlacement")
        let screenID=saved?["display"] as? String
        let display=NSScreen.screens.first { screenID != nil && self.screenID($0)==screenID }
        guard let visible=(display ?? self.screen ?? NSScreen.main)?.visibleFrame else { return }
        let size=NSSize(width:min(size.width,visible.width),height:min(size.height,visible.height))
        let right=saved?["right"] as? Double ?? 25
        let bottom=saved?["bottom"] as? Double ?? 40
        let x=min(max(visible.maxX-right-size.width,visible.minX),visible.maxX-size.width)
        let y=min(max(visible.minY+bottom,visible.minY),visible.maxY-size.height)
        setFrame(NSRect(origin:NSPoint(x:x,y:y),size:size),display:true)
    }

    func saveDraggedPosition() {
        guard let display=screen ?? NSScreen.main else { return }
        let visible=display.visibleFrame
        var saved:[String:Any]=["right":max(0,visible.maxX-frame.maxX),"bottom":max(0,frame.minY-visible.minY)]
        saved["display"]=screenID(display)
        UserDefaults.standard.set(saved,forKey:"petPlacement")
        place(size:frame.size)
    }

    override func performKeyEquivalent(with event:NSEvent)->Bool {
        if event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command,
           let field=firstResponder as? NSTextView, field.isEditable {
            switch event.charactersIgnoringModifiers?.lowercased() {
            case "v": field.paste(nil); return true
            case "c": field.copy(nil); return true
            case "x": field.cut(nil); return true
            case "a": field.selectAll(nil); return true
            case "z": field.undoManager?.undo(); return true
            default: break
            }
        }
        return super.performKeyEquivalent(with:event)
    }
}
final class App:NSObject,NSApplicationDelegate{
    let pet=PetState()
    var window:PetWindow!, status:NSStatusItem!, timer:Timer?, boardTimer:Timer?
    func applicationDidFinishLaunching(_ note:Notification){
        window=PetWindow(contentRect:NSRect(x:0,y:0,width:325,height:254),styleMask:[.borderless],backing:.buffered,defer:false)
        window.title="小魔 · 桌宠";window.isOpaque=false;window.backgroundColor = .clear;window.hasShadow=true;window.level = .floating
        window.collectionBehavior=[.canJoinAllSpaces,.fullScreenAuxiliary]
        let host=NSHostingView(rootView:PetView(pet:pet));host.sizingOptions=[];window.contentView=host
        window.place(size:window.frame.size)
        pet.onResize={ [weak self] in
            guard let self=self else{return}
            let desired=self.pet.viewingBoard ? CGSize(width:455,height:550) : self.pet.compact ? CGSize(width:170,height:116) : CGSize(width:325,height:self.pet.teaching ? 276:254)
            self.window.place(size:desired)
        }
        status=NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength);status.button?.image=NSImage(systemSymbolName:"pawprint.fill",accessibilityDescription:"小魔")
        let menu=NSMenu();let show=menu.addItem(withTitle:"显示小魔",action:#selector(reveal),keyEquivalent:"");show.target=self
        menu.addItem(withTitle:"退出小魔",action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q");status.menu=menu
        timer=Timer.scheduledTimer(withTimeInterval:10,repeats:true){[weak self] _ in self?.pet.tick()}
        boardTimer=Timer.scheduledTimer(withTimeInterval:60,repeats:true){[weak self] _ in self?.pet.refreshBoard();self?.pet.refreshFeedback()}
        pet.scheduleQuietExpiry()
        pet.refreshFeedback()
        pet.refreshBoard()
        reveal()
    }
    @objc func reveal(){NSApp.activate(ignoringOtherApps:true);window.makeKeyAndOrderFront(nil)}
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool{reveal();return true}
}
@main
struct XiaoMoMain {
    static func main() {
        let application=NSApplication.shared
        let delegate=App()
        application.delegate=delegate
        application.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate){application.run()}
    }
}
