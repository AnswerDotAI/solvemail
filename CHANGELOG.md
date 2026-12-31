# Changelog

<!-- do not remove -->

## 0.1.15

### Bug Fixes

- Reject negative `max_results` and handle empty pages in `Gmail._search` ([#19](https://github.com/AnswerDotAI/solvemail/pull/19)), thanks to [@jph00](https://github.com/jph00)


## 0.1.14

### Bug Fixes

- Reject Gmail labels from another client ([#18](https://github.com/AnswerDotAI/solvemail/pull/18)), thanks to [@jph00](https://github.com/jph00)


## 0.1.13

### Bug Fixes

- Avoid “Fwd: None” when forwarding subjectless messages ([#17](https://github.com/AnswerDotAI/solvemail/pull/17)), thanks to [@jph00](https://github.com/jph00)


## 0.1.12

### New Features

- Rewrite solvemail as an async Gmail client using fastgws and add pyskills integration ([#16](https://github.com/AnswerDotAI/solvemail/issues/16))


## 0.1.11

### Bug Fixes

- Stop retrying Gmail writes to avoid duplicate sends ([#15](https://github.com/AnswerDotAI/solvemail/pull/15)), thanks to [@jph00](https://github.com/jph00)


## 0.1.10

### New Features

- Rename `view_msg` to `view_email` for consistency ([#9](https://github.com/AnswerDotAI/solvemail/pull/9)), thanks to [@ncoop57](https://github.com/ncoop57)

### Bug Fixes

- Fix reply formatting and plain-text rendering ([#14](https://github.com/AnswerDotAI/solvemail/pull/14)), thanks to [@jph00](https://github.com/jph00)


## 0.1.9

### New Features

- Audit send events ([#10](https://github.com/AnswerDotAI/solvemail/issues/10))
