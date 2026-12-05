import { type ReactNode } from 'react'
import { Empty } from './kit'
import { Loader } from './Loader'

export interface Column<T> {
  header: string
  cell: (row: T) => ReactNode
  align?: 'right'
}

/** A table on wide screens and a stack of labelled cards on phones. */
export function DataTable<T>({ rows, columns, rowKey, loading, empty, caption }: {
  rows: T[] | undefined
  columns: Column<T>[]
  rowKey: (row: T) => string
  loading?: boolean
  empty: { title: string; text?: string; icon?: ReactNode; action?: ReactNode }
  caption: string
}) {
  if (loading) return <Loader variant="table" />
  if (!rows?.length) return <Empty title={empty.title} icon={empty.icon} action={empty.action}>{empty.text}</Empty>
  return (
    <div className="overflow-x-auto">
      <table className="table table-cards">
        <caption className="sr-only">{caption}</caption>
        <thead><tr>{columns.map((c, i) => <th key={i} scope="col" className={c.align === 'right' ? '!text-right' : ''}>{c.header || <span className="sr-only">Actions</span>}</th>)}</tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map((c, i) => <td key={i} data-label={c.header} className={c.align === 'right' ? 'md:!text-right tabular' : ''}>{c.cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
