import { useState, type FormEvent } from 'react'
import { send, type Answer } from './api'
import { StatusTag } from './ui'

const EXAMPLES = ['배송 불만은 어떤 내용이야?', '불만 비율이 가장 높은 카테고리는?', '교환을 포기한 고객은 왜 포기했어?']

const TOOLS: Record<string, string> = {
  search_reviews: '리뷰 찾기',
  count_reviews: '건수 세기',
  complaint_rates: '카테고리별 불만 비율',
}
const NAMES: Record<string, string> = { category: '카테고리', main: '주 불만', action: '조치', rating: '별점' }

/** 도구에 넣은 조건을 사람이 읽는 말로 바꾼다. */
export function describe({ tool, input }: Answer['steps'][number]): string {
  const words = Object.entries(input).flatMap(([key, value]) => {
    if (key === 'limit' || key === 'offset' || value === null || value === false) return []
    if (key === 'complaints_only') return '불만 리뷰만'
    if (key === 'gave_up') return '교환 포기 고객만'
    if (key === 'group_by') return `${NAMES[String(value)]}별`
    if (key === 'keywords') return (value as string[]).length ? `낱말 ${(value as string[]).join(', ')}` : []
    return `${NAMES[key] ?? key} ${value}`
  })
  return [TOOLS[tool] ?? tool, ...(words.length ? [words.join(' / ')] : [])].join(': ')
}

export function Ask({ batch }: { batch: string }) {
  const [text, setText] = useState('')
  const [asked, setAsked] = useState('')
  const [answer, setAnswer] = useState<Answer>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function ask(question: string) {
    setText(question)
    setAsked(question)
    setAnswer(undefined)
    setError('')
    setBusy(true)
    try {
      setAnswer(await send<Answer>('POST', '/ask', { batch, question }))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!busy && text.trim().length >= 2) ask(text.trim())
  }

  return (
    <div className="mx-auto grid max-w-3xl grid-cols-1 gap-5">
      <form onSubmit={submit} className="rounded-lg border border-line bg-panel p-5">
        <label htmlFor="question" className="text-lg font-semibold">
          리뷰에 대해 물어보세요
        </label>
        <p className="mt-1 text-sm text-muted">AI가 리뷰를 찾아 읽고 근거와 함께 답해요. 날짜와 상품명은 데이터에 없어요.</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <input
            id="question"
            className="control min-w-0 flex-1 basis-64"
            value={text}
            maxLength={300}
            onChange={(e) => setText(e.target.value)}
          />
          <button className="primary" disabled={busy || text.trim().length < 2}>
            {busy ? '찾는 중' : '질문하기'}
          </button>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {EXAMPLES.map((q) => (
            <button key={q} type="button" className="control text-sm" disabled={busy} onClick={() => ask(q)}>
              {q}
            </button>
          ))}
        </div>
      </form>
      <div aria-live="polite">
        {busy && <p className="p-5 text-muted motion-safe:animate-pulse">리뷰를 찾아 읽고 있어요. 보통 10~30초 걸려요.</p>}
        {error && (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md bg-danger-soft p-4 text-danger">
            <p>{error}</p>
            <button className="control text-ink" onClick={() => ask(asked)}>
              다시 물어보기
            </button>
          </div>
        )}
        {answer && <Result question={asked} answer={answer} batch={batch} />}
      </div>
    </div>
  )
}

function Result({ question, answer, batch }: { question: string; answer: Answer; batch: string }) {
  const { reviews, numbers } = answer.unverified
  return (
    <article className="rounded-lg border border-line bg-panel p-5">
      <p className="text-sm text-muted">{question}</p>
      <h2 className="mt-1 text-lg font-semibold">{answer.summary}</h2>
      {(reviews.length > 0 || numbers.length > 0) && (
        <p className="mt-3 rounded-md bg-edit-soft p-3 text-edit">
          {numbers.length > 0 && `조회 결과에 그대로 나오지 않는 숫자가 있어요: ${numbers.join(', ')}. `}
          {reviews.length > 0 && `조회하지 않은 리뷰 인용은 뺐어요: ${reviews.join(', ')}. `}
          직접 확인해 주세요.
        </p>
      )}
      <ol className="mt-4 grid grid-cols-1 gap-5">
        {answer.points.map((p, i) => (
          <li key={i}>
            <p>{p.text}</p>
            {p.reviews.map((code) => {
              const r = answer.cited[code]
              return (
                r && (
                  <a
                    key={code}
                    href={`?${new URLSearchParams({ view: 'review', batch, id: String(r.id) })}`}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-2 block rounded-md border border-line bg-paper p-3 hover:border-control"
                  >
                    <span className="flex flex-wrap items-center gap-2 text-sm text-muted">
                      {r.code}, 별점 {r.rating}, {r.category}
                      <StatusTag status={r.status} />
                    </span>
                    <span className="mt-1 block">{r.body}</span>
                  </a>
                )
              )
            })}
          </li>
        ))}
      </ol>
      {answer.steps.length > 0 && (
        <details className="mt-5 border-t border-line pt-3 text-sm text-muted">
          <summary className="cursor-pointer">어떻게 찾았나요? (조회 {answer.steps.length}번, {answer.seconds}초)</summary>
          <ul className="mt-2 grid gap-1">
            {answer.steps.map((s, i) => (
              <li key={i}>{describe(s)}</li>
            ))}
          </ul>
        </details>
      )}
    </article>
  )
}
