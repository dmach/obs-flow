# obs-flow-git-ssh

A decoupled, model-agnostic component for handling Git operations over OpenSSH.
Handles SSH public key validation, fingerprinting, `SSH_ORIGINAL_COMMAND` parsing,
and safe execution of Git transport subprocesses (`git-upload-pack`, `git-receive-pack`).
