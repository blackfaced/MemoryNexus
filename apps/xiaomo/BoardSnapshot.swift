import Foundation

struct BoardRequest: Decodable, Identifiable {
    struct ID: Hashable {
        let session, request: String
    }
    let session, request, question, title, url: String
    let created: Int64
    var id: ID { ID(session:session,request:request) }
}

struct BoardAgent: Decodable, Identifiable {
    let id, client, actor, status, detail, question, intent, at, reference, url: String
    var verified:Bool? = nil
}
struct BoardLink: Decodable {
    let peer, title, actor, reason, at, latest, detail: String
}
struct BoardSource: Decodable {
    let client, latest: String
}
struct BoardTask: Decodable, Identifiable {
    let id, title, taskID: String
    let agents: [BoardAgent]
    let urgent, historical, shared: Bool
    let links: [BoardLink]
}
struct BoardSnapshot: Decodable {
    let groups: [BoardTask]
    let sources: [BoardSource]
    let brief, crossBrief, readAt: String
    let errors: [String:String]
    let waiting, asked, updates: Int
    let canUndo: Bool
    var requests: [BoardRequest]? = nil

    func waitingDuring(_ absence: DateInterval) -> [BoardRequest] {
        guard absence.duration>=15*60 else {return []}
        return (requests ?? []).filter {
            let created=Date(timeIntervalSince1970:Double($0.created)/1000)
            return created > absence.start && created <= absence.end
        }
    }

    // Recreate all eligible transitions. Unchanged events retain their place in the pending queue.
    func reminders(since previous: BoardSnapshot?) -> [Reminder] {
        let old=Dictionary(uniqueKeysWithValues:(previous?.groups ?? []).flatMap{$0.agents}.map{($0.id,$0)})
        var events=[Reminder]()
        for task in groups where !task.historical {
            for agent in task.agents where agent.verified ?? (errors[agent.client] == nil) {
                let prior=old[agent.id]
                let waiting=agent.status=="等你答复"
                guard waiting || previous != nil else { continue }
                guard prior?.status != agent.status || prior?.reference != agent.reference ||
                      (waiting && prior?.question != agent.question) else { continue }
                let kind:ReminderKind, scene:String, lines:[String]
                switch agent.status {
                case "等你答复":
                    kind = .waiting; scene="有个搭档正在等你答复"
                    lines=["搭档在这件事上等你回句话。","哥们儿，搭档在等你聊这件事。","这件事，搭档想听你一句话。"]
                case "本轮结束":
                    kind = .finished; scene="有个搭档刚结束本轮工作"
                    lines=["搭档把这件事收好啦。","这件事，搭档这轮收工了。","哥们儿，搭档刚忙完这件事。"]
                case "本轮中断":
                    kind = .stopped; scene="有个搭档的本轮工作中断了"
                    lines=["搭档做这件事时中断了。","这件事，搭档这轮中途停下了。"]
                case "本轮失败":
                    kind = .failed; scene="有个搭档的本轮工作失败了"
                    lines=["搭档这轮没跑通这件事。","这件事，搭档这回没跑成。"]
                default: continue
                }
                events.append(Reminder(kind:kind,key:agent.id,scene:scene,lines:lines,actor:agent.client,
                                       title:shortTitle(task.title),revision:agent.reference+"|"+agent.question,topic:task.id))
            }
        }
        if previous == nil && events.isEmpty {
            if errors.isEmpty {
                events.append(Reminder(kind:.clear,key:"startup",scene:"目前没有搭档等你答复",
                    lines:["哥们儿，暂时没看到谁在等你。","这会儿没人催你，慢慢来。","我瞅了一圈，暂时没人等你回话。"]))
            } else {
                events.append(Reminder(kind:.partial,key:"startup",scene:"部分任务来源暂时读不到",
                    lines:["有些进度没读全，点开看看？","有一路消息还没对上，我再瞅瞅。"]))
            }
        }
        return events
    }

    func confirms(_ reminder: Reminder) -> Bool {
        switch reminder.kind {
        case .clear: return waiting==0 && errors.isEmpty
        case .partial: return waiting==0 && !errors.isEmpty
        case .returnNote: return !(requests ?? []).isEmpty
        case .paw: return waiting==0 && asked==0 && errors.isEmpty
        case .idle,.appSwitch: return true
        default:
            for task in groups where !task.historical {
                if let agent=task.agents.first(where:{$0.id==reminder.key}) {
                    guard agent.verified ?? (errors[agent.client] == nil) else {return false}
                    let status:[ReminderKind:String]=[.finished:"本轮结束",.failed:"本轮失败",.stopped:"本轮中断",.waiting:"等你答复"]
                    return agent.status==status[reminder.kind] && agent.reference+"|"+agent.question==reminder.revision
                }
            }
            return false
        }
    }

    private func shortTitle(_ text: String) -> String {
        text.count > 12 ? String(text.prefix(11))+"…" : text
    }
}
