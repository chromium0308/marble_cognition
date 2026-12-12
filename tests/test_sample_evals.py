import json
from dataclasses import replace

from marble_cognition import sample_replay as evals


def test_replay_measures_only_labeled_sample_parameters(monkeypatch):
    control = evals.run(evals.PolicyConfig())
    assert control["overall"]["rollouts"] == 6
    assert control["overall"]["branch_acc"] == 1
    assert control["overall"]["param_match"] == 1
    assert control["overall"]["param_measured"] == 4
    assert control["workflows"]["invoice-follow-up"]["param_match"] is None
    assert control["workflows"]["invoice-follow-up"]["param_measured"] == 0

    original_propose = evals.RuleDecider.propose

    def propose_with_changed_values(self, facts, tracker):
        proposal = original_propose(self, facts, tracker)
        if proposal is None or proposal.action is None:
            return proposal
        action = proposal.action
        params = {
            "draft_reminder": {"body": "INV-118 placeholder"},
            "schedule_follow_up": {"date": "2099-01-01"},
            "route": {"queue": "Incorrect queue"},
        }.get(action.kind)
        return replace(proposal, action=replace(action, params=params)) if params else proposal

    monkeypatch.setattr(evals.RuleDecider, "propose", propose_with_changed_values)
    mutated = evals.run(evals.PolicyConfig())
    assert mutated["overall"]["param_measured"] == 4
    assert mutated["overall"]["param_match"] == 0
    assert [row["param_match"] for row in mutated["rollouts"] if row["rollout"].startswith("demo-")] == [
        None,
        None,
    ]


def test_marble_eval_replay_samples_runs_the_sample_replay(monkeypatch, tmp_path, capsys):
    from marble_cognition.evals import main

    monkeypatch.setattr(evals, "REPO", tmp_path)
    assert main(["replay-samples"]) == 0
    report = json.loads((tmp_path / "out" / "backtest.json").read_text(encoding="utf-8"))
    assert report["overall"]["rollouts"] == 6
