## Summary

The interaction mode used by human workers with AI (using it to automate their tasks or augment them for tasks completion) could have a large effect on AI's overall impact on the economy.
An open question in this area to what extent interaction mode is a property of the task.

I studied this question by comparing the interaction mode found in the chats logs in WildChat, a public dataset, with the interaction mode reported by the Anthropic Economic Index.
Ranking 491 O*NET tasks by their augmentation rate in each dataset, the two orderings barely agree: Spearman's rho = 0.065, with a 95% confidence interval of −0.02 to 0.15.
For comparison, AEI's own month-to-month ordering correlates at 0.91, and its Claude.ai and first-party API populations at 0.58.

Grouping the tasks into the 29 broader work activities they belong to does show a moderate correlation, though a fragile one. So the two deployments agree, roughly, about which *kinds* of work skew augmentative, while agreeing not at all about which specific task within a kind does.

This result does not rule out that some tasks are more amenable to a given interaction mode; however it suggests that task alone cannot predict the interaction mode used (relative to other tasks).
This leaves room for influencing the mode that workers use within a given AI deployment (though this study measures only that two deployments differ not why, so further study would be needed to determine this).

## The importance of AI interaction mode

AI may have a transformative effect on the economy over the next 10 years, particularly on labour markets.
AI may bring risks, such as large-scale job displacement, as well as opportunities such as major gains in living standards[^1].
One way that we might hope to guide the effect of AI on labour markets is by influencing whether workers interact with AI in an augmentative or automative mode.
To guide these efforts, a useful question is to what extent interaction mode is a property of the task vs depending on features of the deployment such as the model or coding harness used.

## Is interaction mode a feature of the task?

One previous study which has analyzed the interfacion modes with AI is the Anthropic Economic Index (AEI).
The AEI analyzes the economic impacts of Claude and has published reports periodically, most recently publishing May 2026 data.
They have published measures of the rate of automation and augmentation for economic tasks using the O*NET database, across multiple time periods and between the Claude.ai product and Anthropic's first party API.

However, a comparison with a non-Anthropic dataset provides a stronger test as it varies the users, the interface and the model all at once.
My hypothesis was that if interaction mode is a property of the task, it should survive that.

For this study the WildChat dataset was used because classifications of the chats into O*NET tasks was pre-existing.
Every O*NET task with at least 25 WildChat conversations that AEI also publishes was included for a total 491 tasks.

For the classifier, an LLM judge was given the same prompt as was used by AEI to classify a sample of WildChat conversations into one of five modes:
- Directive and Feedback Loop are automative
- Task Iteration, Learning and Validation are augmentative.

## Ranking by task finds no effect

I used Spearman's rank correlation statistic (rho), to remove differences between datasets or analysis methodology (such as the LLM judge) that shift the augmentation share across all tasks.

The results calculated relative to the Claude.ai's May 2026 data, are:

| Comparison | Tasks | rho | 95% CI |
| --- | --- | --- | --- |
| Claude.ai, May 2026 vs April 2026 | 2,274 | 0.91 | 0.90 – 0.92 |
| Claude.ai vs first-party API, both May 2026 | 1,790 | 0.58 | 0.54 – 0.61 |
| **Claude.ai May 2026 vs WildChat** | **491** | **0.065** | **−0.02 – 0.15** |

The first two rows are reference points calculated from the AEI data.
The month-to-month figure is AEI's pipeline measuring the same population twice, so it is roughly the ceiling this method reaches when the task really is held fixed.
The first-party API figure holds the classifier, the period and the vendor constant while the interface and user base is changed, which results in about a third lower correlation.

Against these reference points, the correlation between Wildchat and Claude.ai was much weaker, nearly non-existent.
The confidence interval contains 0 and is quite narrow, indicating a null result.

Because the three correlations are measured over different sets of tasks, I repeated all three using only tasks covered by the WildChat draw.
The picture is unchanged (0.92, 0.54 and 0.065) so the near-zero result is not an artifact of the smaller task set.

### How different are the rates themselves?

Rank correlation deliberately ignores levels, but the levels differ substantially.
WildChat averages 32.5% augmentation across tasks against AEI's 48.1%, and the median task differs by 23 percentage points.
That gap mixes a genuine population difference with judge differences that cannot be separated here, so it is best read as a measured shift in the data rather than a finding about different usage patterns.

Both datasets have a wide distrubtion of augmentation shares per task. 
The standard deviations of augmentation shares was 16.9 and 19.0 points across tasks, with no task pinned at the 100% augmentation share ceiling. Neither side is compressed into a narrow band, so the null is not a case of there being nothing to rank.

## Ranking by work activity may suggest a moderate effect

Although no effect was found when correlating ranks on a per-task basis across the WildChat and AEI data,
grouping the 491 tasks into the 29 O*NET Generalized Work Activities they belong to and correlating the group means gives rho = 0.49 (p = 0.015 by a permutation test that holds the group sizes fixed).

However, 9 of the groups only contain one task and the result weakens when the groups are filtered by a minimum number of tasks.

min tasks │ groups │  rho   │   p   │
├───────────┼────────┼──────┼───────┤
│ 1         │ 29     │ 0.49 │ 0.015 │
├───────────┼────────┼──────┼───────┤
│ 3         │ 21     │ 0.42 │ 0.083 │
├───────────┼────────┼──────┼───────┤
│ 5         │ 17     │ 0.43 │ 0.111 │
├───────────┼────────┼──────┼───────┤
│ 10        │ 11     │ 0.06 │ 0.862 │
└───────────┴────────┴──────┴───────

Requiring at least 3 tasks per activity gives rho = 0.42 (p = 0.083); at least 5 gives 0.43 (p = 0.111); at least 10 gives 0.06.
Note that the estimate barely moves across the first three thresholds while the p-value degrades which indicates a stable effect losing statistical power as the number of groups falls, not of an effect disappearing.
The correlation reduces significantly with a minimum task count of 10.
At this minimum task count, only 11 groups remain and the augmentation share means bunch around a 14 point band and it is unclear if the correlation weakens due to the effect weaken or due to range restriction and sampling error.

![Work Activity Dumbell](out/figures/fig3-dumbbell-work-activity-white.svg)

A possible explanation for the difference between the task-level correlation and the work activity level correlation is discussed below.

### O*NET task assignment limitation
A significant limitation of the study is the difference between the O*NET task assignment methodology used by AEI and by the Open Economic Index.
AEI maps via clustering and tree search; OEI via embedding retrieval followed by an LLM filter.
These are genuinely different pipelines, so "task 1234" may not refer to quite the same set of conversations in the two datasets.
It is possible that the methodologies cause the two datasets to disagree about what task a conversation belongs to, but that the disagreement doesn't go beyond the work activity task families.

## Discussion and Future Directions

The study did not find evidence that task alone can predict the automative vs augmentation interaction mode of users relative to other tasks while finding limited evidence that the relationship between work activity and interaction mode survives across AI deployments. 

A possible reading of this result is there is room for other factors to affect whether a task is relatively augmented or automated by AI.
For example, it is possible that factors such as user interface design or the trajectory of AI model capabilities will impact interaction mode.
Further study could explore the relationship between these factors and iteraction mode as well as further clarify the relationship between task and interaction modes.
Concrete examples of directions include:
- Analysis using other augmentation vs automation taxonomies
- Analysis using other open datasets such as ShareChat

## Methodoloy and raw results

The analysis code published on GitHub: [https://github.com/jrhender/aut-aug-research].

[^1]: https://www.wemustactnow.ai/