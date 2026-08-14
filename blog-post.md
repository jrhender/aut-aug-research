


## Summary

The interaction mode used by human workers with AI (using it to automate their tasks or augment them for tasks completion) could have a large effect on AI's overall impact on the economy.
An open question in this area to what extent interaction mode is a property of the task.

I studied this question by comparing the interaction mode found in the chats logs in WildChat, a public dataset, with the interaction mode reported by the Anthropic Economic Index.
The study did not find evidence of interaction mode being a property of task: the rank of the tasks by their automation/augmentation rate did not correlate between datasets.

This result does not rule out that some tasks are more amenable to a given interaction mode; however it suggests that task alone cannot predict the interaction mode used (relative to other tasks).

This results suggests that the interaction mode is not pre-determined for a given economic task;
There may be room for influencing the mode that workers use within a given AI deployment, thereby steering the broader economic impact of AI.

## The importance of AI interaction mode

AI may have a transformative effect on the economy over the next 10 years, particularly on labour markets.
AI may bring risks, such as large-scale job displacement, as well as opportunities such as major gains in living standards[^1].
One way that we might hope to guide the effect of AI on labour markets is by influencing whether workers interact with AI in an augmentative or automative mode.

## Is interaction mode a feature of the task?

To guide these efforts, a useful question is to what extent interaction mode is a property of the task vs depending on features of the deployment such as the model or coding harness used.

One previous study which has analyzed the interfacion modes with AI is the Anthropic Economic Index (AEI).
The AEI analyzes the economic impacts of Claude and has published reports periodically, most recently publishing May 2026 data.
They have published measures of the rate of automation and augmentation for economic tasks using the O*NET database, across multiple time periods and between the Claude.ai product and Anthropic's first party API.

However, a comparison with a non-Anthropic dataset provides better evidence as it would represent a significantly different deployment context.
For this study the WildChat dataset was used because classifications of the chats into O*NET tasks was pre-existing.
An LLM judge was given the same prompt as was used by AEI to classify a sample of WildChat conversations into one of five modes:
Directive and Feedback Loop are automative; Task Iteration, Learning and Validation are augmentative.

## Ranking by task finds no effect

Using Spearman's rank correlation statistic (rho), calculated relative to the Claude.ai's May 2026 data, yielded the following results:
(see out/rank_correlations_h2_tasks.csv)

The nearly zero Spearman rho for the Wildchat comparison means that this study was unable to find an effect the task predicts the augmentation share relative to other tasks for a given AI deployment.

[What do the other statistics mean]

### WildChat 

## Ranking by work activity suggests a moderate effect

Although no effect was found when correlating ranks on a per-task basis across the WildChat and AEI data,
comparing augmentation share rank across generalized work activity (GWA) finds a moderate predictive effect.

![Work Activity Dumbell](out/figures/fig3-dumbbell-work-activity-white.svg)

The sections below discuss possible explanations.

### O*NET task assignment limitation
A significant limitation of the study is the difference between the O*NET task assignment methodology used by AEI and by the Open Economic Index.
It is possible that the methodologies cause the two datasets to disagree about what task a conversation belongs to, but that the disagreement doesn't go beyond the work activity task families. 

### Conversation length predicts augmentation share


## Discussion and Next Steps

The Wildchat dataset is 
- A possible confound is the difference between the O*NET task assignment methodology. 

### Future directions
- Other augmentation vs automation taxonomies
- Other open datasets (OpenAI)

## For more information on the methodology

The code as well as  published on GitHub: [https://github.com/jrhender/aut-aug-research].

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

[^1]: https://www.wemustactnow.ai/