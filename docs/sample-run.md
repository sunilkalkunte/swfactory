# A sample run

One small build, on a public repository made for trying swfactory out, in January 2027.

The requirement:

    /swfactory:new "greet() with an empty name returns Hello, stranger"

After `/swfactory:approve` and `/swfactory:build`, the pull request read:

    # 001-greet-empty-name: would merge

    - Rounds used: 1
    - CI: passed
    - Test: reviewed and ready, but the config has no preview command, so there is no link

    ## Verdicts

    - security: pass
    - code: pass
    - approver: pass

    ## Reasons a person must decide

    - none

    ## Findings

    - security: 0 blocking, 0 advisory
    - code: 0 blocking, 0 advisory
    - approver: 0 blocking, 0 advisory

    ## Acceptance criteria

    - AC-1: met
    - AC-2: met
    - AC-3: met

    The spec and the reviewers' text are not published here. They are on the author's machine.

The change:

```diff
 def greet(name):
+    if name == "":
+        return "Hello, stranger"
     return f"Hello, {name}"
```

with a test for it. A person reviewed and merged it. A change this small, in one round with no findings, shows the steps, not how well the reviewers find problems.
