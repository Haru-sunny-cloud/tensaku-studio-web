import { useStudio } from '../store/studioStore';

/** 通信が切れている間と保存を待つ間は、うっかり閉じて入力を失わないようにする */
export function isHoldingInput(): boolean {
  const s = useStudio.getState();
  return s.connection === 'offline' || s.connection === 'restoring' || s.inflight > 0 || !!s.busy;
}
