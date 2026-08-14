
### Datasets

- Used the Open Economic Index as a datasource for the experiment.

### Judge LLM calibration

- Used OpenAI GPT-5.6 Luna as the judge LLM.
- Included every O*NET task with at least 25 eligible WildChat conversations that
  the AEI also publishes (491 tasks) drawing up to 50 conversations from each
- The reported result uses an equal quota of 25 conversations per task, fixed in
  advance, so no task is measured more precisely than another. Repeating the
  analysis at the full depth of 50 gives ρ = 0.07, unchanged
- The AEI prompt sorts each conversation into one of five modes: Directive and
  Feedback Loop are automative; Task Iteration, Learning and Validation are
  augmentative
- Generalized Work Activity (GWA) is a formal level in O*NET's Content Model: a set of ~41 broad descriptions of the behaviours involved in performing work, defined independently of any particular occupation or industry. Examples from your data: Thinking Creatively, Documenting/Recording Information, Analyzing Data or Information, Providing Consultation and Advice to Others.

They sit inside a hierarchy that runs roughly:

Generalized Work Activity (GWA)   ~41   "Analyzing Data or Information"
  └─ Intermediate Work Activity (IWA)
      └─ Detailed Work Activity (DWA)
          └─ Task statement            ~19,000, occupation-specific

So a GWA is an abstraction above the task. A task statement like "Conduct research to obtain factual information and authentic detail, using sources such as newspaper accounts, diaries, and interviews" is specific to particular occupations; the GWA it rolls up to is the general kind of behaviour it exemplifies.

How the mapping was derived here. O*NET doesn't publish a direct task→GWA table, so export_h2_slopegraph.py reconstructs it from the element-ID hierarchy: Tasks to DWAs.txt links each task to its Detailed Work Activities, and a DWA's element ID (e.g. 4.A.2.a.4.I09.D03) is prefixed by its parent GWA's ID (4.A.2.a.4). Taking the five-component prefix recovers the GWA, and Content Model Reference.txt supplies the name. A task mapping to several GWAs is assigned its most frequent one, ties broken by lowest ID — that's h1.onet's rule, reimplemented rather than imported because the original pulls in pandas.

Two things worth flagging about how it's used in this analysis. The 491 drawn tasks land in only 29 of the ~41 GWAs, so a dozen activities are absent entirely — mostly the physical and interpersonal-service ones that don't generate chatbot conversations. And the 29 are wildly uneven: Documenting/Recording Information holds 87 tasks while nine GWAs hold exactly one. That imbalance is why the group analysis carries the min_group_size sweep and the greyed-back rows in fig3 — a "work activity" with one task underneath it is a single task wearing a category's name.

It's also worth noting this grouping is your construction for readability, not something AEI publishes. AEI reports at hierarchy_level 0 (O*NET Task); the roll-up to GWA happens entirely on your side, applied identically to both series.

*This work was done as a BlueDot Impact Technical AI Safety project*
