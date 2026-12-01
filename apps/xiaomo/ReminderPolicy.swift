import Foundation

enum ReminderKind: String {
    case waiting, failed, stopped, finished, clear, partial, idle, returnNote, paw
    case appSwitch = "switch"

    var baseRank: Double {
        switch self {
        case .returnNote: return 5
        case .waiting: return 3
        case .failed: return 1.05
        case .stopped: return 0.9
        case .finished: return 0.7
        case .partial: return 0.6
        case .clear: return 0.5
        case .appSwitch: return 0.44
        case .idle: return 0.4
        case .paw: return 0.3
        }
    }
}

// Measure absence between actual HID inputs. Launching or waking a display
// alone cannot complete an absence, even if the wall clock jumps forward.
struct ReturnTracker {
    private var lastInput: Date?
    private var previousCounts: [UInt32]?

    mutating func observe(now:Date, idle:TimeInterval, counts:[UInt32]) -> DateInterval? {
        defer { previousCounts=counts }
        guard let previousCounts, let lastInput else {
            self.lastInput=now
            return nil
        }
        guard zip(previousCounts,counts).contains(where:{ $0.1 > $0.0 }) else { return nil }
        let input=now.addingTimeInterval(-idle)
        guard input > lastInput else { return nil }
        self.lastInput=input
        guard input.timeIntervalSince(lastInput)>=120 else { return nil }
        return DateInterval(start:lastInput,end:input)
    }
}

enum QuietMode: Equatable {
    case active, indefinite, until(Date)

    init(defaults:UserDefaults) {
        if let deadline=defaults.object(forKey:"quiet") as? Date {self = .until(deadline)}
        else {self = defaults.bool(forKey:"quiet") ? .indefinite : .active}
    }

    func save(to defaults:UserDefaults) {
        if case .until(let deadline)=self { defaults.set(deadline,forKey:"quiet") }
        else { defaults.set(self == .indefinite,forKey:"quiet") }
    }

    var deadline:Date? {
        if case .until(let date)=self {return date}
        return nil
    }

    func expired(at now:Date) -> Bool { deadline.map{now >= $0} ?? false }
}

struct PawInvitation {
    private(set) var deadline:Date?
    mutating func offer(at now:Date) {deadline=now.addingTimeInterval(20)}
    mutating func accept(at now:Date) -> Bool {
        defer {deadline=nil}
        return deadline.map{now < $0} ?? false
    }
}

struct ReminderMoment: Equatable {
    let activity, period: String

    init(activity: String, hour: Int) {
        self.activity=activity
        switch hour {
        case 6..<12: period="morning"
        case 12..<18: period="afternoon"
        case 18..<24: period="evening"
        default: period="night"
        }
    }
}

struct Reminder: Equatable {
    let kind: ReminderKind
    let key, scene: String
    var lines: [String] = []
    var actor = ""
    var title = ""
    var revision = ""
    var topic = ""
    var source: String { actor.isEmpty ? "desktop" : actor }

    func render(_ line: String) -> String {
        guard !actor.isEmpty else { return line }
        return line.replacingOccurrences(of:"搭档",with:actor)
                   .replacingOccurrences(of:"这件事",with:"「"+title+"」")
    }
}

struct PendingReminder {
    let reminder: Reminder
    let queued: Date

    func fresh(at now:Date) -> Bool {
        let age=now.timeIntervalSince(queued)
        switch reminder.kind {
        case .waiting: return true // Revalidated against the latest harness snapshot.
        case .returnNote: return age < 180
        case .paw: return age < 60
        case .appSwitch: return age < 60
        case .idle: return true // Removed on user activity.
        case .clear,.partial: return age < 180
        default: return age < 600
        }
    }
}

struct ReminderPolicy {
    var counts: [String:Int] = [:]

    // Bounded positive evidence with three prior observations per feature.
    func affinity(_ r: Reminder, _ m: ReminderMoment) -> Double {
        let k=r.kind.rawValue
        func support(_ feature:String) -> Double {
            let n=Double(counts[feature,default:0])
            return n/(3+n)
        }
        return 0.14*support(k) + 0.15*support(k+"|"+r.source) + 0.16*support("topic|"+r.topic)
             + 0.10*support("moment|"+m.activity) + 0.27*support(k+"|"+m.activity)
             + 0.18*support(k+"|"+m.activity+"|"+m.period)
    }

    func next(_ candidates:[PendingReminder], at now:Date, moment:ReminderMoment,
              sinceSpeech:TimeInterval, hourlyCount:Int) -> Reminder? {
        guard hourlyCount<8, sinceSpeech>=90 else { return nil }
        var best: (reminder:Reminder, rank:Double, queued:Date)?
        for candidate in candidates where candidate.fresh(at:now) {
            let r=candidate.reminder, learned=affinity(r,moment)
            // A pending reply always wins. Ordinary reports can wait for a preferred moment.
            let rank=r.kind.baseRank+0.8*learned
            let ordinary = r.kind == .finished || r.kind == .stopped || r.kind == .appSwitch || r.kind == .idle || r.kind == .paw
            if ordinary {
                let gap=max(90,160-100*learned)
                let settle=(r.kind == .idle || r.kind == .appSwitch || r.kind == .paw) ? 0 : max(0,24-40*learned)
                if sinceSpeech<gap || now.timeIntervalSince(candidate.queued)<settle { continue }
                if hourlyCount>=4 && rank<0.66 { continue }
            }
            if let old=best, old.rank>rank || (old.rank==rank && (old.queued<candidate.queued ||
                (old.queued==candidate.queued && old.reminder.key<=r.key))) { continue }
            best=(r,rank,candidate.queued)
        }
        return best?.reminder
    }
}
