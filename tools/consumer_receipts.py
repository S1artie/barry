# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Drive maintained artifact consumers and the explicit ABI11 tooling bridge."""
from __future__ import annotations
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
from consumers import Session



def c_consumer_command(auth, target):
    """Construct the selected static or explicit shared-library C command."""
    artifacts = auth["product_artifacts"]
    if target == "c-static":
        prefix = [artifacts["c_static_consumer"]]
    elif target == "c-shared":
        prefix = [artifacts["c_shared_consumer"], "--library", artifacts["c_shared"]]
    else:
        raise ValueError("unknown maintained C consumer")
    return [*prefix, "--participants", str(auth["allocation"]["requested_participants"])]



def deployment_receipts(targets, build_proofs, consumer_commands, *, preparation_authenticator=None):
    """Authenticate every explicitly selected deployment before launching owners.

    Receipt arguments are repeated TARGET=PATH assignments. C consumers share
    Rust's receipt, never another target's proof or an automatically built product.
    """
    from prepare_consumers import authenticate_inputs
    if preparation_authenticator is not None:
        authenticate_inputs = preparation_authenticator

    names = tuple(name for target in targets
                  for name in (("c-static", "c-shared") if target == "c" else (target,)))
    supported = {"rust", "java", "wasm", "wasm-threads", "c-static", "c-shared"}
    if not names or len(set(names)) != len(names) or any(name not in supported for name in names):
        raise ValueError("select distinct maintained deployment targets")
    scopes = {name: "rust" if name.startswith("c-") else name for name in names}
    required = set(scopes.values())

    def assignments(values):
        result = {}
        for value in values:
            target, separator, path = value.partition("=")
            if not separator or target not in required or target in result or not path:
                raise ValueError("receipts must be unique required TARGET=PATH assignments")
            result[target] = Path(path).resolve(strict=True)
        if set(result) != required:
            raise ValueError("every selected deployment requires its own build and commands receipts")
        return result

    proofs, commands = assignments(build_proofs), assignments(consumer_commands)
    authenticated = {
        target: authenticate_inputs(commands[target], proofs[target], required_targets=(target,))
        for target in sorted(required)
    }
    if "rust" in required and len(required) > 1:
        from prepare_consumers import load_publication

        publication = authenticated["rust"]["publication"]
        selected = load_publication(publication["path"], required_products=tuple(sorted(required)))
        if (selected.identity != publication
                or any(selected.proofs[target] != proofs[target]
                       or selected.products[target]["execution_identity"] != authenticated[target]["execution_identity"]
                       for target in required)):
            raise ValueError("deployments do not belong to the same authenticated publication")
    result = {}
    for name in names:
        scope = scopes[name]
        auth = authenticated[scope]
        if name.startswith("c-"):
            normal = c_consumer_command(auth, name)
            evaluation = [*normal, "--ready"]
        else:
            normal = auth["commands"]["selftest_commands"][scope]
            evaluation = auth["commands"]["evaluation_commands"][scope]
        result[name] = {"authentication": auth, "command": list(evaluation),
                        "selftest_command": list(normal)}
    return result




class QualitySession:
    """One real public engine in a process group managed by IsolatedWorker.

    Executable commands must have been prepared/authenticated before spawning.
    No build, target substitution, expected value, or retry occurs here.
    """

    def __init__(self, target, commands=None):
        commands = {} if commands is None else commands
        command = None if target == "ctypes" else commands[target]
        self.directory = tempfile.TemporaryDirectory(prefix="barry-quality-")
        try:
            self.session = Session(
                target, command, operation="scan",
                initialization_timeout=60 if command is not None else None,
                request_timeout=5 if command is not None else None,
                own_process_group=False)
            self.ready_info = self.session.ready_info
            # A previously imported installed Barry cannot masquerade as the
            # repository sources authenticated by the parent cohort.
            if target == "ctypes":
                source_root = (ROOT / "src/python/src/barry").resolve()
                for name, module in tuple(sys.modules.items()):
                    if name == "barry" or name.startswith(("barry.", "barry_")):
                        filename = getattr(module, "__file__", None)
                        if filename and not Path(filename).resolve().is_relative_to(source_root):
                            raise RuntimeError("loaded Barry execution source is outside the authenticated checkout: " + filename)
        except BaseException:
            try:
                if hasattr(self, "session"):
                    self.session.close()
            finally:
                self.directory.cleanup()
            raise

    def scan(self, data, width, height, stride, *, budget_ms=500, max_regions=32,
             symbology_mask=None, ean_upc_subtypes=15, supplement_policy=0,
             itf_subtypes=7, itf_min_length=0, itf_max_length=-1):
        entry = None
        if self.session.consumer is not None:
            from raw_protocol import manifest_entry
            entry = manifest_entry("current", data, width, height, stride, Path(self.directory.name))
        return self.session.scan(data, width, height, stride, entry,
                                 budget_ms=budget_ms, max_regions=max_regions,
                                 symbology_mask=symbology_mask, ean_upc_subtypes=ean_upc_subtypes,
                                 supplement_policy=supplement_policy, itf_subtypes=itf_subtypes,
                                 itf_min_length=itf_min_length, itf_max_length=itf_max_length)

    def close(self):
        try:
            self.session.close()
        finally:
            self.directory.cleanup()
