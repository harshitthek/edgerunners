"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const reconcile = require("../.github/scripts/feedback.cjs");
const publish = require("../.github/scripts/publish.cjs");

test("the title is child environment data only, and spawn failures stay private", () => {
  const title = "[run] attack\n::warning::unsafe $(false) \"";
  let call;
  const env = {GITHUB_OUTPUT: "/private/result"};
  assert.equal(publish(title, env, (...args) => {
    call = args;
    return {status: 0};
  }), true);
  assert.deepEqual(call.slice(0, 2), ["python3", ["-B", "-m", "engine.host", "publish"]]);
  assert.equal(call[2].env.EDGERUNNERS_TITLE, title);
  assert.equal(call[2].env.GITHUB_OUTPUT, env.GITHUB_OUTPUT);
  assert.equal(call[2].shell, false);
  assert.equal(call[2].stdio, "ignore");
  assert.equal(env.EDGERUNNERS_TITLE, undefined);
  assert.equal(publish(title, env, () => {throw Error(title);}), false);
  assert.equal(publish(title, env, () => ({status: null, error: Error(title)})), false);
});

const identity = {
  GITHUB_REPOSITORY: "example/edgerunners",
  GITHUB_REPOSITORY_ID: "400",
  EDGERUNNERS_ISSUE_ID: "123",
  EDGERUNNERS_ISSUE_NUMBER: "5",
};
const accepted = {
  status: "accepted", changed: true, reason: "ok", turn: 1, run_id: 1, encounter_id: 1,
  summary: "attack dealt 10 damage.", retry_after: 0, highlights: [],
};

function mock() {
  const calls = [];
  const labels = ["unrelated"];
  const comments = [];
  let closed = false;
  let exists = false;
  const issues = {
    getLabel: async ({name}) => {
      calls.push("lookup");
      if (!exists) throw {status: 404};
      return {data: {name}};
    },
    createLabel: async ({name}) => {
      calls.push("create label");
      exists = true;
      throw {status: 422};
    },
    listLabelsOnIssue: async () => ({data: labels.map(name => ({name}))}),
    addLabels: async args => {
      calls.push("attach");
      labels.push(...args.labels);
    },
    listComments: async () => ({data: comments}),
    createComment: async ({body}) => {
      calls.push("comment");
      comments.push({body, id: 8, user: {login: "github-actions[bot]", type: "Bot", id: 41898282}});
    },
    updateComment: async ({body, comment_id}) => {
      calls.push("repair");
      assert.equal(comment_id, 8);
      comments.find(c => c.id === 8).body = body;
    },
    get: async () => ({data: {
      id: 123, number: 5, state: closed ? "closed" : "open",
      get body() { throw Error("Issue body read"); },
    }}),
    update: async args => {
      assert.equal(args.state, "closed");
      calls.push("close");
      closed = true;
    },
  };
  return {calls, comments, labels, issues, api: {
    rest: {issues},
    paginate: async (method, params) => (await method(params)).data,
  }};
}

test("422 is verified and an interrupted closure repairs without duplicate feedback", async () => {
  const {calls, comments, labels, issues, api} = mock();
  const close = issues.update;
  issues.update = async () => { throw {status: 403}; };
  await assert.rejects(reconcile(api, identity, accepted));
  assert.deepEqual(labels, ["unrelated", "game-move"]);
  assert.equal(comments.length, 1);
  assert.match(comments[0].body, /400\/issue\/123/);
  assert.match(comments[0].body, /blob\/state\/BOARD.md/);
  issues.update = close;
  await reconcile(api, identity, accepted);
  await reconcile(api, identity, accepted);
  assert.deepEqual(calls.filter(k => k !== "lookup"), ["create label","attach","comment","close"]);
});

test("a copied marker from a player cannot own the bot comment", async () => {
  const {comments, calls, api} = mock();
  await reconcile(api, identity, accepted);
  comments[0].user = {login: "player", id: 8, type: "User"};
  comments[0].id = 9;
  await reconcile(api, identity, accepted);
  assert.equal(comments.length, 2);
  comments[1].body = comments[1].body.split("\n")[0] + "\nold";
  await reconcile(api, identity, accepted);
  assert.equal(calls.at(-1), "repair");
});

test("missing label after 422, denied access and throttling stop before effects", async () => {
  for (const status of [422, 403, 429, 500]) {
    const {calls, issues, api} = mock();
    issues.createLabel = async () => {throw {status};};
    await assert.rejects(reconcile(api, identity, accepted));
    assert.equal(calls.filter(x => x === "lookup").length, status === 422 ? 2 : 1);
    assert(!calls.includes("attach") && !calls.includes("comment") && !calls.includes("close"));
  }
});

test("cooldown feedback is bounded, invalid results leave the issue alone", async () => {
  const {api, calls, labels, comments} = mock();
  await assert.rejects(reconcile(api, identity, {...accepted, status: "error", changed: false}));
  assert.deepEqual(calls, []);
  await reconcile(api, identity, {...accepted, status: "rejected", changed: false, reason: "cooldown",
    retry_after: 299, summary: "@everyone [bad](https://invalid.example)"});
  assert.deepEqual(labels, ["unrelated","invalid-move"]);
  assert.match(comments[0].body, /299/);
  assert.doesNotMatch(comments[0].body, /@everyone|invalid\.example/);
});

test("wrong issue, transferred issue, PR and invalid event data cannot be mutated", async () => {
  for (const mismatch of [{id: 13}, {number: 1}, {pull_request: {}}, {state: "unknown"}]) {
    const {api, issues, calls} = mock();
    issues.get = async () => ({data: {id: 123, number: 5, state: "open", ...mismatch}});
    await assert.rejects(reconcile(api, identity, accepted));
    assert.deepEqual(calls, []);
  }
  for (const invalid of ["", "0", "123\n", "wrong"]) {
    const {api, calls} = mock();
    await assert.rejects(reconcile(api, {...identity, EDGERUNNERS_ISSUE_ID: invalid}, accepted));
    assert.deepEqual(calls, []);
  }
});

test("ambiguous comment delivery is recovered by checking the marker before posting", async () => {
  const {calls, comments, issues, api} = mock();
  const post = issues.createComment;
  issues.createComment = async args => {
    await post(args);
    throw {status: 502};
  };
  await assert.rejects(reconcile(api, identity, accepted));
  assert(!calls.includes("close"));
  await reconcile(api, identity, accepted);
  assert.equal(comments.length, 1);
  assert.equal(calls.filter(c => c === "comment").length, 1);
  assert.equal(calls.at(-1), "close");
});

test("a mismatched label after a creation race is never attached", async () => {
  const {api, calls, issues} = mock();
  let found = false;
  issues.getLabel = async () => {
    if (!found) {
      found = true;
      throw {status: 404};
    }
    return {data: {name: "different"}};
  };
  await assert.rejects(reconcile(api, identity, accepted));
  assert.deepEqual(calls, ["create label"]);
});
