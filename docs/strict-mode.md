# Strict mode

swfactory's hooks and records are a safety net: an agent using your login can merge, change your branch rules or forge the records. Strict mode gives agents a GitHub account of their own that GitHub itself holds back. swfactory does not set it up. `/swfactory:strict` checks it.

It is optional. It was tried on a public repository; a private one may need a paid GitHub plan.

**It does nothing while the agent can reach your login.** An agent running as you on your computer can read your keychain, SSH keys and saved tokens. Run agents somewhere those are not, such as a separate user account, virtual machine or container. swfactory has not yet run a build in one; see [In a Codespace](#in-a-codespace) for what has been tried.

## Set it up

1. **A second GitHub account** for agents only. GitHub's terms allow one free automation account. Turn on two-factor authentication.
2. **Invite it** to the repository as a collaborator, never as an admin.
3. **Its token:** a classic token with `repo` and `read:org`, **without** `workflow`, and with an expiry. It reaches every repository that account can, so keep that to the ones agents work on. Sign it in only where agents run.
4. **`.github/CODEOWNERS`** on the default branch. Own everything, then leave out the folders an agent may merge alone:

       * @your-account
       /docs/

   Keep tests, CI, `CODEOWNERS`, `factory.config.json`, dependency files and security code owned.
5. **A ruleset** on the default branch, with nobody on its bypass list:
   - require a pull request, with **zero** required approvals and **review from code owners**;
   - dismiss stale approvals when commits are pushed;
   - require the `checks` job, with GitHub Actions as its source, on an up-to-date branch.

A change to an owned file now waits for your review, whatever its spec says. A change only to the folders you left out can still merge by itself, if swfactory's [auto-merge](../README.md#auto-merge-experimental) conditions hold too. Requiring one approval or more makes every change wait.

## What you still do yourself

Push changes under `.github/workflows/`, including the file `/swfactory:init` writes: a classic token without `workflow` is not allowed to.

## In a Codespace

A Codespace opened as the agent account was tried on the boundary alone, without building anything in it. It held no other login, and GitHub still refused an unapproved merge. **Its built-in token could push a changed workflow**, although it lists no permissions. A workflow pushed to a branch can run commands in GitHub Actions before you review it, so treat the repository's Actions secrets as within the agent's reach.

## Check it

Where the agents run, in the repository:

    /swfactory:strict

Each item is **in place**, **not in place** or **could not check**. Run with your own login it will say you are an admin: that is the login agents should not have.
