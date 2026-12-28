import copy
import json
import unittest
from unittest.mock import patch

from tools import bootstrap_server_scopes as b


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        self.account = "123456789012"
        pilot = b.WORKSHOP_DOMAIN
        def scope(domain):
            slug = "draft-" + domain.replace(".", "-")
            return dict(domain=domain, tenantId=slug, draftId=slug, repo=slug)
        def binding(row):
            return dict(domain=row["domain"], repo=row["repo"], environment="test",
                        roleArn=f"arn:aws:iam::{self.account}:role/{row['repo']}-test-deploy")
        self.active, self.reserved, self.target = map(scope, ["active.example", "reserved.example", pilot])
        self.scopes = [self.active, self.reserved]
        self.rules = b.build_authz_rules({"version": 1, "scopes": [self.active]}, [binding(self.active)], "test")
        self.added = b.build_authz_rules({"version": 1, "scopes": [self.target]}, [binding(self.target)], "test")
        self.initial = self.pair(self.scopes, self.rules)
        self.final = self.pair(self.scopes + [self.target], self.rules + self.added)
        self.registry = dict(version=2, owner="LynxPardelle", drafts=[
            dict(domain=pilot, repo=b.WORKSHOP_REPO, deploymentEnvironments=["test"],
                 localPath="drafts/" + pilot, githubUrl="https://github.com/LynxPardelle/" + b.WORKSHOP_REPO + ".git")
        ])
        self.args = dict(registry=self.registry, target_scope=self.target, target_binding=binding(self.target),
                         environment="test", expected_owner=self.account)

    @staticmethod
    def pair(scopes, rules):
        return b.canonical_json_bytes({"version": 1, "scopes": scopes}), b.canonical_json_bytes(rules)

    def build(self, pair, **changes):
        return b.build_workshop_bundle(scope_bytes=pair[0], authz_bytes=pair[1], **{**self.args, **changes})

    def approved(self, pair=None):
        return patch.multiple(b, WORKSHOP_BEFORE=b._workshop_pair(*(pair or self.initial)),
                              WORKSHOP_AFTER=b._workshop_pair(*self.final))

    def test_add_only_and_repeat_as_noop(self):
        with self.approved():
            self.assertEqual(self.build(self.initial), (*self.final, "add"))
            self.assertEqual(self.build(self.final), (*self.final, "noop"))
            self.assertEqual(json.loads(self.final[1])[:-1], self.rules)

    def test_generic_path_and_unreviewed_baselines_still_refuse(self):
        with self.assertRaises(b.BootstrapError):
            self.build(self.initial)
        args = {k: v for k, v in self.args.items() if k != "registry"}
        with self.assertRaises(b.BootstrapError):
            b.build_isolated_bundle(scope_bytes=self.initial[0], authz_bytes=self.initial[1], **args)
        with self.approved():
            for pair in [(self.initial[0], self.final[1]), (self.final[0], self.initial[1]),
                         (self.initial[0] + b" ", self.initial[1])]:
                with self.assertRaises(b.BootstrapError):
                    self.build(pair)
            with patch.object(b, "WORKSHOP_AFTER", "a" * 64), self.assertRaises(b.BootstrapError):
                self.build(self.initial)

    def test_other_owner_environment_identity_and_reactivation_refused(self):
        with self.approved():
            for changes in (dict(environment="production"), dict(expected_owner="999999999999"),
                            dict(target_scope=dict(self.target, tenantId="foreign")),
                            dict(target_binding=dict(self.args["target_binding"], environment="production"))):
                with self.assertRaises(b.BootstrapError):
                    self.build(self.initial, **changes)
            for changes in (dict(owner="other"), dict(deploymentEnvironments=["test", "production"]),
                            dict(repo="draft-elsewhere")):
                reg = copy.deepcopy(self.registry)
                reg["drafts"][0].update(changes)
                with self.assertRaises(b.BootstrapError):
                    self.build(self.initial, registry=reg)
            reg = copy.deepcopy(self.registry)
            reg["drafts"].append({"domain": self.reserved["domain"], "repo": self.reserved["repo"]})
            with self.assertRaises(b.BootstrapError):
                self.build(self.initial, registry=reg)
            reg["drafts"][-1]["domain"] = "different.example"
            with self.assertRaises(b.BootstrapError):
                self.build(self.initial, registry=reg)
            reg["drafts"][-1]["repo"] = "draft-different-example"
            self.assertEqual(self.build(self.initial, registry=reg)[2], "add")

    def test_even_pinned_invalid_state_fails_closed(self):
        for pair in [self.pair(self.scopes, []), self.pair(self.scopes, self.rules * 2),
                     self.pair(self.scopes, [dict(self.rules[0], actions=["getSite"])]),
                     self.pair(self.scopes, self.added), self.pair(self.scopes, [{"domains": []}]),
                     self.pair([self.active, dict(self.reserved, tenantId=b.WORKSHOP_REPO)], self.rules)]:
            with self.approved(pair), self.assertRaises(b.BootstrapError):
                self.build(pair)
