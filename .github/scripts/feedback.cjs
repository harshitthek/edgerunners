"use strict";

function requireValue(value) {
  if (!value) throw new Error("Invalid Issue feedback.");
}

function outcome(result) {
  const {status, changed, reason, summary, retry_after: delay} = result;
  if (status === "accepted") {
    requireValue(changed === true && reason === "ok" && delay === 0);
    // A single code span keeps even old summaries inert in Markdown.
    requireValue(typeof summary === "string" && /^[ -~]{1,160}$/.test(summary));
    return "Move accepted. `" + summary.replaceAll("`", "'") + "`";
  }
  requireValue(status === "rejected" && changed === false);
  if (reason === "cooldown") {
    requireValue(Number.isInteger(delay) && delay > 0 && delay <= 300);
    return `Cooldown active. At resolution, ${delay} seconds remained.`;
  }
  const reasons = {
    invalid_command: "Unknown command. Choose a move on the current board.",
    stale: "The board changed before this move arrived. Choose a new move.",
    unavailable: "That move is unavailable. Check the current board for valid moves.",
  };
  requireValue(delay === 0 && Object.hasOwn(reasons, reason));
  return reasons[reason];
}

async function ensureLabel(issues, scope, name) {
  async function exists() {
    try {
      const {data} = await issues.getLabel({...scope, name});
      requireValue(data.name === name);
      return true;
    } catch (err) {
      if (err.status !== 404) throw err;
      return false;
    }
  }
  if (await exists()) return;
  try {
    await issues.createLabel({...scope, name, color: name === "game-move" ? "147d66" : "b64a20"});
  } catch (err) {
    if (err.status !== 422 || !(await exists())) throw err;
  }
}

module.exports = async function reconcile(github, env, result) {
  const path = env.GITHUB_REPOSITORY;
  const repoId = env.GITHUB_REPOSITORY_ID;
  const issueId = env.EDGERUNNERS_ISSUE_ID;
  const number = env.EDGERUNNERS_ISSUE_NUMBER;
  requireValue(/^[a-zA-Z0-9_-]{1,39}\/[a-zA-Z0-9_.-]{1,100}$/.test(path));
  requireValue([repoId, issueId, number].every(s => /^[1-9][0-9]{0,19}$/.test(s)));
  const [owner, repo] = path.split("/");
  requireValue(repo !== "." && repo !== "..");
  const scope = {owner, repo};
  const target = {...scope, issue_number: number};
  const marker = `<!-- edgerunners ${repoId}/issue/${issueId} -->`;
  const board = `https://github.com/${path}/blob/state/BOARD.md`;
  const body = `${marker}\n${outcome(result)}\n\n[Latest board](${board})`;
  const name = result.changed ? "game-move" : "invalid-move";
  const issues = github.rest.issues;
  const {data} = await issues.get(target);
  requireValue(!data.pull_request && String(data.id) === issueId && String(data.number) === number);
  requireValue(data.state === "open" || data.state === "closed");
  const page = {...target, per_page: 100};
  const labels = await github.paginate(issues.listLabelsOnIssue, page);
  if (!labels.some(label => label.name === name)) {
    await ensureLabel(issues, scope, name);
    await issues.addLabels({...target, labels: [name]});
  }
  const comments = await github.paginate(issues.listComments, page);
  const owned = comments.filter(c =>
    c.user?.id === 41898282 && c.user.type === "Bot" && c.user.login === "github-actions[bot]" &&
    c.body?.split("\n", 1)[0] === marker
  );
  requireValue(owned.length <= 1);
  if (!owned.length) {
    await issues.createComment({...target, body});
  } else if (owned[0].body !== body) {
    await issues.updateComment({...scope, comment_id: owned[0].id, body});
  }
  if (data.state === "open") await issues.update({...target, state: "closed"});
};
