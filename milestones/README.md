# Milestones

Version 3.0.0. The DAG in DAG.json is acyclic with four
milestones, m1 through m4, each pointing at its checkpoint
directory under checkpoints. Every checkpoint carries a
snapshot description, a metrics file recording the snapshot
digest, and a verify.sh script that runs the compliance scan
and the checkpoint check into a temporary directory, so no
sealed file is rewritten and no bytecode is left behind.
Hour boxes sum to the forty hour estimate in the DAG.
