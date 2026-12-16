// ADR-006 offline experiment, loaded only by the loopback browser test.
// The scripted planner receives JSON observations, never the editor or media.
// It can select a read-only tool, not supply clips, request URLs or write a revision.
import * as client from "/assets/studio/api.js";
import {revisionFields, savedMatchCommand} from "/assets/studio/clipedit.js";
import {savedTrialIndex, trialMatch} from "/assets/studio/crosscut_bridge.js";

async function inspectFlanks(editing, trial, signal) {
    const {clips, project} = editing;
    const run = trial.runs.find(r => r.id === clips[0].runId && r.sourceSha256 === clips[0].sourceSha256);
    if (!run?.completedEligible) throw Error("首尾录像尚未完成分析。");
    const view = await client.inspect(project, run.id, signal);
    if (!client.matchesInspection(view, project, run)) throw Error("原片身份已变化。");
    return [0, 2].map(index => {
        const clip = clips[index];
        const event = view.timeline.find(e => e.eventId === clip.eventId);
        const frames = view.evidence.filter(frame => frame.kind === "image"
            && event?.evidenceIds.includes(frame.id) && clip.evidenceIds.includes(frame.id)
            && clip.startUs <= frame.startUs && frame.startUs < clip.endUs);
        return {shot:index + 1, facts:event?.displayFacts || [], images:frames.length};
    });
}

export async function observeCrosscut({editing, trial, locks, instruction, planner, signal}) {
    const command = savedMatchCommand(instruction);
    if (!command?.flankTerm || editing.clips.length !== 3) throw Error("仅试验已保存的三镜交叉剪。");
    savedTrialIndex(editing.clips, 2);
    const observations = [], stop = Symbol("stop");
    const choose = async action => {
        signal.throwIfAborted();
        const request = {instruction, actions:[action, "stop"], observations};
        const reply = await planner.complete(structuredClone(request));
        signal.throwIfAborted();
        if (!reply || Object.keys(reply).length !== 1 || !request.actions.includes(reply.tool)) {
            throw Error("试验只允许当前只读工具或停止。");
        }
        if (reply.tool === "stop") throw stop;
    };
    try {
        await choose("inspect");
        observations.push({tool:"inspect", flanks:await inspectFlanks(editing, trial, signal)});
        await choose("review");
        const result = await trialMatch(editing, trial, locks, revisionFields, signal, command, null, async pick => {
            observations.push({tool:"review", fact:pick.fact, frameUs:pick.attempts.at(-1).frameUs,
                retained:!!pick.retained, trimSeconds:command.trim});
            await choose("preview");
        });
        return {status:"preview", observations, proposal:result.proposal};
    } catch (error) {
        if (error !== stop) throw error;
        return {status:"stopped", observations};
    }
}
