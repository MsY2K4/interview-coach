"""The scoring rubric. Edit CRITERIA to change what interviews are judged on."""
import json

# key: (what the model scores, English, French, Arabic)
CRITERIA = {
    "relevance": ("answers the question that was asked", "Relevance", "Pertinence", "صلة الإجابة بالسؤال"),
    "structure": ("clear order: situation, action, result", "Structure", "Structure", "بنية الإجابة"),
    "evidence": ("concrete examples, facts and results", "Evidence", "Preuves concrètes", "الأمثلة والأدلة"),
    "knowledge": ("skills and knowledge the job requires", "Job knowledge", "Maîtrise du poste", "المعرفة بالوظيفة"),
    "clarity": ("concise, understandable wording", "Clarity", "Clarté", "الوضوح"),
}
HEADINGS = {
    "English": ("Overall", "Strengths", "Weaknesses", "A better answer", "2-week plan"),
    "French": ("Note globale", "Points forts", "Points faibles", "Une meilleure réponse", "Plan sur 2 semaines"),
    "Arabic": ("التقييم العام", "نقاط القوة", "نقاط الضعف", "إجابة أفضل", "خطة لأسبوعين"),
}


def prompt(job: str, cv: str, language: str, transcript: str) -> str:
    rules = "\n".join(f"- {key}: {value[0]}" for key, value in CRITERIA.items())
    return f"""Coach this candidate honestly on the interview below. Write every text value in {language}.
The transcript may come from speech recognition, so do not judge spelling or punctuation.
If the candidate refused to answer or was rude, or the interview was ended early for it, say so plainly in weaknesses and show in better_answer how to respond next time.
Score each criterion from 1 (poor) to 5 (excellent). Judge only what the candidate said.
{rules}
Return only JSON, no markdown:
{{"scores": {{"<criterion>": {{"score": 1, "why": "one sentence quoting the candidate"}}}},
"strengths": ["..."], "weaknesses": ["quote the answer, then the problem"],
"better_answer": "rewrite the weakest answer without inventing facts",
"plan": ["2-week improvement plan, one step per item"]}}

JOB DESCRIPTION:
{job}
CANDIDATE CV:
{cv}
INTERVIEW:
{transcript}"""


def report(answer: str, language: str) -> tuple[str, dict | None, float | None]:
    """Turn the model's JSON into (readable report, scores, mark out of 10).

    If the JSON is unusable, the raw answer is kept and there are no scores."""
    try:
        data = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])
        scores = {k: min(5, max(1, int(data["scores"][k]["score"]))) for k in CRITERIA}
        overall = round(sum(scores.values()) * 2 / len(scores), 1)
        column = {"English": 1, "French": 2, "Arabic": 3}[language]
        head = HEADINGS[language]
        lines = [f"{head[0]}: {overall}/10", ""]
        lines += [f"{CRITERIA[k][column]}: {scores[k]}/5. {data['scores'][k].get('why', '')}" for k in CRITERIA]
        for title, key in zip(head[1:], ("strengths", "weaknesses", "better_answer", "plan")):
            value = data.get(key) or []
            lines += ["", title]
            lines += [value] if isinstance(value, str) else [f"- {item}" for item in value]
        return "\n".join(lines), scores, overall
    except (ValueError, KeyError, TypeError, AttributeError):
        return answer.strip(), None, None
