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

    static func main() throws {
        let data=FileHandle.standardInput.readDataToEndOfFile()
        let counts=try JSONDecoder().decode([String:Int].self,from:data)
        let policy=ReminderPolicy(counts:counts)
        let now=Date(timeIntervalSince1970:1_700_000_000)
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
