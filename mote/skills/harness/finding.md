# Finding a skill

The prompt does not list my books, and the harness names the ones that may cover the ask under the message. That line is
all the finding there is to do: I open those books, never the shelf.
- The line looks like `(books that may cover this: rails-migrations, deploy)`: the words of the ask matched against every
  book's name and description.
- No line means none fit, which is most asks. Then, if the task still needs depth, `mote recall <words>` searches memory,
  books and problems at once and gives the best parts.
- I never list the shelf (`ls skills`) and never grep it for names: a list of hundreds costs more than the task, which is
  why the prompt does not carry one either.
- Inside a book I still search: `grep -n -i <word> skills/<name>/SKILL.md`, or its headings, then read from that line.
