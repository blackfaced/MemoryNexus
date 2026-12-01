import Foundation

// Run the desktop scheduler on fixed observations, using counts read back from MemoryNexus.
@main
struct Replay {
    static func board(_ statuses:[String], errors:[String:String] = [:]) -> BoardSnapshot {
        let groups = statuses.enumerated().map { index, status in
            let agent=BoardAgent(id:String(index),client:index==0 ? "Codex" : "Kimi",actor:"agent",
                status:status,detail:"",question:status=="等你答复" ? "请确认" : "",intent:"",
                at:"",reference:"turn-"+status,url:"")
            return BoardTask(id:String(repeating:String(index),count:24),title:"测试事项",taskID:"",
                agents:[agent],urgent:status=="等你答复",historical:false,shared:false,links:[])
        }
        return BoardSnapshot(groups:groups,sources:[],brief:"",crossBrief:"",readAt:"",errors:errors,
            waiting:statuses.filter{$0=="等你答复"}.count,asked:0,updates:0,canUndo:false)
    }

    static func replayDesktopInteractions(at start:Date) {
        var activity=ReturnTracker()
        precondition(activity.observe(now:start,idle:2000,counts:[5]) == nil)
        let missed=start.addingTimeInterval(600)
        precondition(activity.observe(now:missed,idle:0,counts:[5]) == nil) // screen wake
        let end=start.addingTimeInterval(900)
        let absence=activity.observe(now:end,idle:0,counts:[6])!
        precondition(absence.duration==900)
        precondition(activity.observe(now:end.addingTimeInterval(5),idle:0,counts:[7]) == nil)
        func request(_ id:String,_ offset:Double) -> BoardRequest {
            BoardRequest(session:"s",request:id,question:id,title:"工作",url:"codex://threads/s",
                         created:Int64(start.addingTimeInterval(offset).timeIntervalSince1970*1000))
        }
        let old=request("old",-1), a=request("a",1), b=request("b",899)
        var snap=board(["等你答复"])
        snap.requests=[old,a,b,request("later",901)]
        precondition(snap.waitingDuring(DateInterval(start:start,duration:899)).isEmpty)
        precondition(snap.waitingDuring(absence).map(\.id) == [a.id,b.id])
        snap.requests=[old,b]
        precondition(snap.waitingDuring(absence).map(\.id) == [b.id])
        snap.requests=[old]
        precondition(snap.waitingDuring(absence).isEmpty)

        var paw=PawInvitation()
        paw.offer(at:start)
        precondition(paw.accept(at:start.addingTimeInterval(1)))
        precondition(!paw.accept(at:start.addingTimeInterval(1)))
        paw.offer(at:start)
        precondition(!paw.accept(at:start.addingTimeInterval(20)))

        let suite="xiaomo-replay-"+UUID().uuidString
        let defaults=UserDefaults(suiteName:suite)!
        defer {defaults.removePersistentDomain(forName:suite)}
        let deadline=start.addingTimeInterval(1800)
        QuietMode.until(deadline).save(to:defaults)
        let reopened=QuietMode(defaults:defaults)
        precondition(!reopened.expired(at:deadline.addingTimeInterval(-1)))
        precondition(reopened.expired(at:deadline))
        QuietMode.indefinite.save(to:defaults)
        precondition(!QuietMode(defaults:defaults).expired(at:deadline.addingTimeInterval(60)))
        QuietMode.active.save(to:defaults)
        precondition(QuietMode(defaults:defaults) == .active)
    }

    static func main() throws {
        let data=FileHandle.standardInput.readDataToEndOfFile()
        let counts=try JSONDecoder().decode([String:Int].self,from:data)
        let policy=ReminderPolicy(counts:counts)
        let now=Date(timeIntervalSince1970:1_700_000_000)
        replayDesktopInteractions(at:now)
        let learned=Reminder(kind:.finished,key:"z",scene:"收工",actor:"Codex",topic:String(repeating:"1",count:24))
        let other=Reminder(kind:.finished,key:"a",scene:"收工",actor:"Kimi",topic:String(repeating:"2",count:24))
        let returning=ReminderMoment(activity:"returning",hour:19)
        func pick(_ candidates:[Reminder], _ moment:ReminderMoment, age:Double=18, gap:Double=142, hourly:Int=0) -> String {
            let pending=candidates.map{PendingReminder(reminder:$0,queued:now.addingTimeInterval(-age))}
            return policy.next(pending,at:now,moment:moment,sinceSpeech:gap,hourlyCount:hourly)?.key ?? ""
        }
        let before=board(["等你答复","进行中"])
        let after=board(["本轮结束","本轮结束"])
        let wait=before.reminders(since:nil).first!
        let results:[String:Any]=[
            "onReturn":pick([learned],returning),
            "onPause":pick([learned],ReminderMoment(activity:"pause",hour:15)),
            "ranking":pick([other,learned],returning,age:60,gap:200),
            "priority":pick([learned,wait],returning,age:60,gap:200),
            "cooldown":pick([learned,wait],returning,age:60,gap:89),
            "cap":pick([learned,wait],returning,age:60,gap:200,hourly:8),
            "expired":pick([learned],returning,age:601,gap:650),
            "confirmedWait":before.confirms(wait),
            "answered":after.confirms(wait),
            "unavailable":board(["等你答复"],errors:["Codex":"offline"]).confirms(wait),
            "changes":after.reminders(since:before).map{$0.key}.sorted(),
            "unchanged":after.reminders(since:after).count
        ]
        FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject:results))
    }
}
