"use strict";

// Explicit opt-in only. The form owns validation and never restores a sign-off.
function attachLocalDraft({draftKey, id, snapshot, restore, dirty}) {
  const fail = message => { throw new Error(message); };
  const saveDraft = document.getElementById("save-draft");
  const resumeDraft = document.getElementById("resume-draft");
  const clearDraft = document.getElementById("clear-draft");
  const draftNote = document.getElementById("draft-note");
  let lastDraft = null, saving = false;
  function draftButtons() {
    document.getElementById("draft-warning").hidden = true;
    saveDraft.hidden = saving || lastDraft !== null;
    resumeDraft.hidden = saving || lastDraft === null;
    clearDraft.hidden = lastDraft === null;
  }
  function draftError(message) {
    saving = false;
    draftButtons();
    document.getElementById("draft-warning").hidden = false;
    draftNote.textContent = message + " 当前输入已保留，请及时下载记录。";
  }
  function unchangedStorage() {
    if (localStorage.getItem(draftKey) !== lastDraft) fail("其他窗口已更改草稿，请重新打开后核对。");
  }
  function persistDraft() {
    if (!saving) return;
    try {
      unchangedStorage();
      const raw = JSON.stringify({...snapshot(), id});
      if (new TextEncoder().encode(raw).length > 4194304) fail("草稿超过 4 MiB。");
      localStorage.setItem(draftKey, raw);
      lastDraft = raw;
      draftButtons();
      draftNote.textContent = "已存本机，继续填写会自动保存。重新打开后请手动恢复。";
    } catch (error) { draftError("草稿未保存。" + error.message); }
  }
  saveDraft.onclick = () => { saving = true; persistDraft(); };
  resumeDraft.onclick = () => {
    try {
      unchangedStorage();
      const draft = JSON.parse(lastDraft);
      if (draft?.id !== id) fail("草稿与当前页面不符。");
      if (dirty() && !confirm("恢复会覆盖当前填写内容，继续吗？")) return;
      restore(draft);
      saving = true; draftButtons();
      draftNote.textContent = "已恢复并继续自动保存。请重新核对后亲自勾选复核。";
    } catch (error) { draftError("无法恢复。" + error.message); }
  };
  clearDraft.onclick = () => {
    if (!confirm("删除此浏览器中的本次草稿并停止自动保存？页面现有输入会保留。")) return;
    try {
      unchangedStorage();
      localStorage.removeItem(draftKey);
      lastDraft = null; saving = false; draftButtons();
      draftNote.textContent = "本机草稿已删除，当前填写内容仍保留。";
    } catch (error) { draftError("未能删除草稿。" + error.message); }
  };
  try {
    lastDraft = localStorage.getItem(draftKey);
    draftButtons();
    if (lastDraft !== null) draftNote.textContent = "本页有本机草稿，未自动填入。";
  } catch { draftError("此浏览器无法访问本机草稿。"); }

  function pause() {
    if (!saving) return;
    saving = false; draftButtons();
    draftNote.textContent = "已暂停自动保存，导入文件不会覆盖本机草稿。";
  }
  return {save: persistDraft, pause};
}

// Both reference and candidate records must match the strict server parser.
function strictJson(text) {
  const fail = message => { throw new Error(message); };
  const result = JSON.parse(text);
  const tokens = text.match(/"(?:\\.|[^"\\])*"|[{}\[\],:]|true|false|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g);
  let cursor = 0;
  function walk(depth) {
    if (depth > 64) fail("记录嵌套过深。");
    const token = tokens[cursor++];
    if (token === "{") {
      const names = new Set();
      while (tokens[cursor] !== "}") {
        const name = JSON.parse(tokens[cursor++]);
        if (names.has(name)) fail("记录包含重复字段。");
        names.add(name); cursor++; walk(depth + 1);
        if (tokens[cursor] === ",") cursor++;
      }
      cursor++;
    } else if (token === "[") {
      while (tokens[cursor] !== "]") {
        walk(depth + 1);
        if (tokens[cursor] === ",") cursor++;
      }
      cursor++;
    } else if (token.startsWith('"')) {
      if (!JSON.parse(token).isWellFormed()) fail("文字不是有效Unicode。");
    } else if (!["true", "false", "null"].includes(token) && !Number.isFinite(JSON.parse(token))) fail("记录包含无效数字。");
  }
  walk(0);
  return result;
}
