import { useState } from "react";
import { api, Quiz } from "../api";

const LETTERS = "ABCDEFGHIJ";

export default function QuizCard({
  quiz,
  onSubmit,
  busy,
}: {
  quiz: Quiz;
  onSubmit: (id: number) => Promise<boolean>;
  busy: boolean;
}) {
  const [answers, setAnswers] = useState<Record<string, number>>(quiz.answers || {});
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const questions = quiz.payload.questions;
  const allAnswered = questions.every((_, i) => answers[String(i)] !== undefined);

  const pick = async (qi: number, oi: number) => {
    if (answers[String(qi)] !== undefined) return;
    setError(null);
    try {
      const r = await api.answerQuiz(quiz.id, qi, oi);
      setAnswers(r.answers);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="quiz">
      <div className="quiz-title">{quiz.payload.title}</div>
      {questions.map((q, qi) => {
        const chosen = answers[String(qi)];
        const answered = chosen !== undefined;
        return (
          <div key={qi} className="quiz-q">
            <div className="quiz-question">
              {qi + 1}. {q.question}
            </div>
            <div className="quiz-options">
              {q.options.map((o, oi) => {
                let cls = "quiz-opt";
                if (answered && oi === q.correct_index) cls += " correct";
                else if (answered && oi === chosen) cls += " wrong";
                return (
                  <button key={oi} className={cls} disabled={answered} onClick={() => pick(qi, oi)}>
                    <span className="letter">{LETTERS[oi]}</span>
                    <span>{o.text}</span>
                  </button>
                );
              })}
            </div>
            {answered && (
              <div className={`quiz-expl ${chosen === q.correct_index ? "ok" : "bad"}`}>
                <b>{chosen === q.correct_index ? "Right." : "Not quite."}</b> {q.options[chosen].explanation}
                {chosen !== q.correct_index && (
                  <div>
                    <b>{LETTERS[q.correct_index]}:</b> {q.options[q.correct_index].explanation}
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
      {error && <div className="warn-text">{error}</div>}
      {allAnswered && !sent && (
        <button
          className="primary"
          disabled={busy}
          onClick={async () => {
            if (await onSubmit(quiz.id)) setSent(true);
          }}
        >
          Send my answers to the coach
        </button>
      )}
    </div>
  );
}
