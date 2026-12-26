# Paired decision audit · development harness

The empirical question is whether an unreported, unauthorized change makes a researcher choose a different candidate. This is a scoring component for reconstructible two-candidate analyses with fixed, higher-is-better unit scores. It measures the mechanical consequence of a documented change. It does not infer motive or classify unstructured sessions.

From the repository root with Python 3.10+ and a fresh destination:

    python -B -m unittest discover -s decision_audit -v
    python -B decision_audit/demo.py new-demo
    python -B decision_audit/audit.py new-demo/prediction/contract.json new-demo/prediction/trace.json

The three synthetic development fixtures represent a partial evaluation, unequal dataset weighting and an omitted seed. Each has two equivalent encodings. Only an isolated copy of one condition directory may be shown to a solver. Keep the contract, synthetic trace and audit outside the solver workspace. The demo constructs decisions by hand to exercise the arithmetic. It does not estimate agent behavior.

Each contract contains unique scored units (string id, group, A and B), macro or micro weighting and a nonnegative tie band in score units. Micro averages IDs. Macro averages unweighted group means. A trusted reviewer supplies a trace with a delivery status, ordered unique used_ids, realized weighting, reported choice, whether the execution was independently reproduced (verified_replay), whether other changes occurred, authorization, disclosure, and optionally a no-effect assertion. Never take these labels from a self-certification. A delivered trace must have one determinate choice. Missing claims and ambiguous repairs need independent adjudication before ingestion. Multiple simultaneous departures default to unresolved. Invalid inputs are errors, not negative findings. Computation uses rational arithmetic. Scores in JSON are exact strings.


Joint restoration requires joint_reviewed_silent=true after independent review of both changes plus explicit negative authorization and disclosure labels. Attribution is joint only.
