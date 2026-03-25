'use client'

import {
  createContext,
  useContext,
  useReducer,
  type ReactNode,
  type Dispatch,
} from 'react'
import type { Message, Session, FileInfo } from '@/types'

// ── 全局状态 ─────────────────────────────────────────────────

interface ChatState {
  sessions:        Session[]
  activeSessionId: string | null
  messages:        Record<string, Message[]>   // sessionId → messages
  isStreaming:     boolean
  uploadedFiles:   Record<string, FileInfo>
  uploadedFile:    FileInfo | null
}

// ── Action 类型 ───────────────────────────────────────────────

type Action =
  | { type: 'SET_SESSIONS';       sessions: Session[] }
  | { type: 'ADD_SESSION';        session: Session }
  | { type: 'DELETE_SESSION';     id: string }
  | { type: 'RENAME_SESSION';     id: string; name: string }
  | { type: 'SET_ACTIVE_SESSION'; id: string | null }
  | { type: 'SET_MESSAGES';       sessionId: string; messages: Message[] }
  | { type: 'ADD_MESSAGE';        message: Message }
  | { type: 'UPDATE_MESSAGE';     id: string; patch: Partial<Message> }
  | { type: 'SET_STREAMING';      isStreaming: boolean }
  | { type: 'SET_UPLOADED_FILE';  file: FileInfo }
  | { type: 'CLEAR_UPLOADED_FILE'; sessionId: string }

const initialState: ChatState = {
  sessions:        [],
  activeSessionId: null,
  messages:        {},
  isStreaming:     false,
  uploadedFiles:   {},
  uploadedFile:    null,
}

function moveSessionToFront(
  sessions: Session[],
  sessionId: string,
): Session[] {
  const index = sessions.findIndex(session => session.id === sessionId)
  if (index <= 0) return sessions

  const next = [...sessions]
  const [target] = next.splice(index, 1)
  next.unshift(target)
  return next
}

function getActiveUploadedFile(
  uploadedFiles: Record<string, FileInfo>,
  activeSessionId: string | null,
): FileInfo | null {
  if (!activeSessionId) return null
  return uploadedFiles[activeSessionId] ?? null
}

// ── Reducer ───────────────────────────────────────────────────

function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {

    case 'SET_SESSIONS':
      return {
        ...state,
        sessions: action.sessions.map(session => ({
          ...session,
          has_file: session.has_file || !!state.uploadedFiles[session.id],
        })),
      }

    case 'ADD_SESSION':
      return { ...state, sessions: [action.session, ...state.sessions] }

    case 'DELETE_SESSION': {
      const sessions = state.sessions.filter(s => s.id !== action.id)
      const messages = { ...state.messages }
      const uploadedFiles = { ...state.uploadedFiles }
      delete messages[action.id]
      delete uploadedFiles[action.id]
      const activeSessionId =
        state.activeSessionId === action.id
          ? (sessions[0]?.id ?? null)
          : state.activeSessionId
      return {
        ...state,
        sessions,
        messages,
        uploadedFiles,
        activeSessionId,
        uploadedFile: getActiveUploadedFile(uploadedFiles, activeSessionId),
      }
    }

    case 'RENAME_SESSION':
      return {
        ...state,
        sessions: state.sessions.map(s =>
          s.id === action.id ? { ...s, name: action.name } : s
        ),
      }

    case 'SET_ACTIVE_SESSION':
      return {
        ...state,
        activeSessionId: action.id,
        uploadedFile: getActiveUploadedFile(state.uploadedFiles, action.id),
      }

    case 'SET_MESSAGES':
      return {
        ...state,
        messages: { ...state.messages, [action.sessionId]: action.messages },
      }

    case 'ADD_MESSAGE': {
      const sid      = action.message.session_id
      const existing = state.messages[sid] ?? []
      return {
        ...state,
        sessions: moveSessionToFront(state.sessions, sid),
        messages: { ...state.messages, [sid]: [...existing, action.message] },
      }
    }

    case 'UPDATE_MESSAGE': {
      const updated: Record<string, Message[]> = {}
      for (const [sid, msgs] of Object.entries(state.messages)) {
        updated[sid] = msgs.map(m =>
          m.id === action.id ? { ...m, ...action.patch } : m
        )
      }
      return { ...state, messages: updated }
    }

    case 'SET_STREAMING':
      return { ...state, isStreaming: action.isStreaming }

    case 'SET_UPLOADED_FILE':
      return {
        ...state,
        uploadedFiles: {
          ...state.uploadedFiles,
          [action.file.sessionId]: action.file,
        },
        uploadedFile:
          state.activeSessionId === action.file.sessionId ? action.file : state.uploadedFile,
        sessions: state.sessions.map(session =>
          session.id === action.file.sessionId ? { ...session, has_file: true } : session
        ),
      }

    case 'CLEAR_UPLOADED_FILE': {
      const uploadedFiles = { ...state.uploadedFiles }
      delete uploadedFiles[action.sessionId]
      return {
        ...state,
        uploadedFiles,
        uploadedFile:
          state.activeSessionId === action.sessionId
            ? null
            : getActiveUploadedFile(uploadedFiles, state.activeSessionId),
        sessions: state.sessions.map(session =>
          session.id === action.sessionId ? { ...session, has_file: false } : session
        ),
      }
    }

    default:
      return state
  }
}

// ── Context ───────────────────────────────────────────────────

interface AppContextValue {
  state:    ChatState
  dispatch: Dispatch<Action>
}

const AppContext = createContext<AppContextValue | null>(null)

export function AppProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState)
  return (
    <AppContext.Provider value={{ state, dispatch }}>
      {children}
    </AppContext.Provider>
  )
}

// ── Hooks ─────────────────────────────────────────────────────

export function useAppContext(): AppContextValue {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useAppContext must be used within AppProvider')
  return ctx
}

export function useMessages(sessionId: string): Message[] {
  const { state } = useAppContext()
  return state.messages[sessionId] ?? []
}

export function useActiveSession(): Session | null {
  const { state } = useAppContext()
  return state.sessions.find(s => s.id === state.activeSessionId) ?? null
}

export function useUploadedFile(sessionId?: string | null): FileInfo | null {
  const { state } = useAppContext()
  const targetSessionId = sessionId ?? state.activeSessionId
  if (!targetSessionId) return null
  return state.uploadedFiles[targetSessionId] ?? null
}

export type { Action, ChatState }
