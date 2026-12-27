# Evaluation metrics

What each metric measures, how to read it and why the project uses it or not. The first part covers the metrics of spec 05, which are in [`src/eval/metrics.py`](../src/eval/metrics.py); the second, the best-known metrics that are left for later or not used.

All the numbers in this document are examples. The results of the project will be in `docs/e6_baselines.md`.

## The idea in one minute

A RAG system does two things, and each one is measured apart:

1. **Retrieval:** it looks for the sources that hold the answer. Did it find the right ones, and are they near the top?
2. **Generation:** it writes an answer from those sources. Is it correct, and does it say only what the sources say?

If retrieval fails, a good answer can only come from luck, so it is measured first. In E6 every system returns a ranked list of sources, and only that list is scored.

| Metric | Question it answers | Used for |
| --- | --- | --- |
| Recall@k | How much of what I need is in the first k results? | Both sets |
| Capped recall@k | How close is the list to the best possible one of k results? | Precedents above all |
| MRR | How far down is the first right result? | Golden set above all |
| nDCG@k | Are the right results near the top? | **Main metric of precedents** |
| Recall in 2,000 tokens | How much do I find for the same amount of text? | **Chooses the `fixed` chunks** |

They all go from 0 to 1, and higher is better.

## What counts as a right result

| Set | The question | A result is right when |
| --- | --- | --- |
| Golden, `strict` | `Fact` and `Reason` of a decision, without article references | It covers the version of the cited article that was in force that day |
| Golden, `any_version` | The same | It covers any version of that article |
| Precedents | The same | It is another decision with the same cited article and the same type of penalty |

**`strict` and `any_version` are read together.** If `strict` is 0.50 and `any_version` is 0.80, the system finds the right article but often in the wrong version. That difference is what a filter by date can gain (E7).

## The same results in a different order

The three lists have the same three right results, A, B and C, in different positions:

![Three lists with the same recall at 10 and different MRR and nDCG](../diagrams/metrics-order.svg)

Recall@10 sees no difference between them. The other metrics do, and each one looks at something else. The next sections use List 2, with its right results in positions 2, 4 and 6.

## The metrics we use

### Recall@k

```
recall@k = right items found in the first k results / right items that exist
```

In List 2, recall@5 is 2 / 3 = 0.67, because C is in position 6. Recall@10 is 3 / 3 = 1.

- **Good for:** knowing whether the generator will have what it needs. What is not retrieved cannot be cited.
- **It does not see:** the order inside the first k, or how many wrong results come with the right ones.

It is measured at k = 5, 10 and 20.

### Capped recall@k

```
capped recall@k = right items found in the first k results / min(k, right items that exist)
```

Some decisions have more than 300 precedents. With 10 results, even a perfect list finds only 10 of 315, so its recall@10 is 3 %:

![The best possible recall at 10 falls as the number of relevant decisions grows](../diagrams/metrics-recall-ceiling.svg)

Capped recall divides by what fits in the list, so a perfect list always scores 1. When there are k right items or fewer, it is the same as recall@k.

### MRR (mean reciprocal rank)

```
reciprocal rank = 1 / position of the first right result     (0 if there is none)
MRR             = mean over all the questions
```

In List 2 the first right result is in position 2, so it scores 1 / 2 = 0.50.

- **Good for:** questions with one right answer, such as most of the golden set.
- **It does not see:** anything after the first right result.

Here it looks only at the first 10 results, because long context returns 10 at most and both must be compared on the same terms.

### nDCG@k (normalised discounted cumulative gain)

Each right result adds points, and the lower its position, the fewer it adds:

![What a right result adds in each position, from 1.00 in the first to 0.29 in the tenth](../diagrams/metrics-discount.svg)

```
DCG@k  = sum of 1 / log2(position + 1) of the right results in the first k
nDCG@k = DCG@k / DCG@k of the ideal list, with every right result at the top
```

In List 2, the DCG is 0.63 + 0.43 + 0.36 = 1.42. The ideal list is List 1, with 1 + 0.63 + 0.50 = 2.13. Its nDCG@10 is 1.42 / 2.13 = 0.67.

- **Good for:** questions with many right answers where the order matters. That is why it is the main metric of precedents.
- **It does not see:** how good each result is. Our labels only say right or wrong; the general formula also accepts degrees.

One `fixed` chunk can cover several articles and beat the ideal list, which has one per position. The value is then capped at 1. This cannot happen with precedents.

### Recall in 2,000 tokens

Recall@k is not fair between chunks of different sizes: ten chunks of 2,000 characters bring much more text than ten of 200, and so they cover more articles. This metric gives every system the same room instead of the same number of results: it takes the results in order while they fit in 2,000 tokens, and measures the recall of those.

| Result | Tokens | Total | |
| --- | --- | --- | --- |
| 1: right | 900 | 900 | Counts |
| 2: wrong | 1,000 | 1,900 | Fits, and takes up room |
| 3: right | 100 | 2,000 | Counts |
| 4: right | 50 | 2,050 | Does not fit: it stops here |

With three right items, the recall is 2 / 3 = 0.67. In the application, more text also means more cost and more noise for the model.

### Exact match

1 if the answer is the expected value, 0 if not. It is for questions with one exact answer, such as "how many 5-second penalties were there in 2025?" (E8). It does not apply to a list of sources, so it is not in the results of E6.

### Details that change the numbers

- **An item counts once**, at its first position. Finding the same article three times is not finding three.
- **Several chunks of one decision** are one result, at its best position. In the token budget each one still takes up room.
- **The source decision is removed** from the results of its own question.
- **A source that the model invents** stays in the list as a wrong result.

## From many questions to one number

**Two averages.** The average per question gives every question the same weight. The average per cited article first calculates the mean of each article, and then the mean of those means.

| Cited article | Questions | Recall |
| --- | --- | --- |
| Very common | 90 | 0.90 |
| Rare | 5 | 0.20 |
| Rare | 5 | 0.10 |
| **Per question** | 100 | **0.83** |
| **Per article** | 3 articles | **0.40** |

The first says how the system does on a typical question; the second, whether it also works on uncommon rules. A large difference between them means that one common article hides the rest.

**A 95 % confidence interval.** With other questions of the same kind, the average would be a little different. The interval says by how much, and it gets narrower with more questions:

![The margin of the interval falls from 14 points with 50 questions to 6 with 300](../diagrams/metrics-interval.svg)

With the 50 questions of the long-context test, the margin can reach 14 points. A system with 0.62 and another with 0.58 are then a tie, not a win.

- It is an approximation: `mean ± 1.96 × standard deviation / √n`. If every question scores the same, its width is zero, even with very few questions.
- The interval of the average per article counts articles and not questions, so it is usually wider.

## Other well-known metrics

### Retrieval

| Metric | What it measures | In this project |
| --- | --- | --- |
| Precision@k | Share of the first k results that are right | Not used: most golden questions expect few articles, so it is low even in a perfect list (one right article in 10 results gives 0.10). The token budget already punishes the noise |
| Hit rate@k | 1 if there is at least one right result in the first k | Not used: with one expected item it is the same as recall@k, and with several it hides the ones that are missing |
| F1@k | Balance between precision and recall | Not used, for the same reason as precision |
| R-precision | Precision in the first R results, where R is the number of right items | Not used: similar to capped recall, but with a different cut for each question |
| MAP | Mean of the precision at each right result | Not used: like nDCG, it rewards right results near the top. One of the two is enough |

### Generated answers

E6 generates no answers. These metrics arrive with the judge of E8, which is an LLM checked against labels made by hand.

| Metric | What it measures | In this project |
| --- | --- | --- |
| Faithfulness | Whether the sources support everything the answer says | Planned (E8) |
| Answer correctness | Whether the answer agrees with the reference answer | Planned (E8) |
| Citation precision | Whether each cited source supports its sentence | Planned (E8) |
| Refusal precision and recall | Whether it refuses when it must, and only then | Planned |
| Answer relevance | Whether the answer is about what was asked | Not planned |
| BLEU, ROUGE | Words in common with a reference text | Not used: a correct answer with other words scores low, and a wrong number hardly changes the score |
| BERTScore | Similarity of meaning with a reference text | Not used: "5 seconds" and "10 seconds" are very similar, and here they are different penalties |

**An answer can be faithful and wrong.** If the system retrieves the 2024 version of a rule and explains it well, faithfulness is high and correctness is low. This is why both are needed.

### Operation

| Metric | What it measures |
| --- | --- |
| Latency p50 | Half of the questions take this time or less |
| Latency p95 | 95 % take this time or less. It shows the slow cases that a mean hides |
| Tokens and cost | What each question costs |

They are recorded in every run: a small gain in quality may not be worth ten times the cost.

## How to read a result

1. **Look at the main metric of the set:** nDCG@10 for precedents, and `strict` recall within 2,000 tokens to choose between `fixed` chunks.
2. **Look at the interval** before saying that one system is better.
3. **Compare the two averages**, to see whether it only works with the common articles.
4. **Compare only the same questions**, the same set and the same k.
5. **Do not read the golden set as real quality.** `Fact` often names the infringement in words, so its questions are easier than those of a user. It is for comparing systems and noticing when something gets worse.
6. **Do not read the precedents as truth.** The same article and penalty do not always mean a similar case.

## Changing the figures

`python3 diagrams/make_metrics.py` draws them again. They are calculated with the functions of `src/eval/metrics.py`, so they follow the code.
