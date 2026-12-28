/** 「新しい添削」に入れた答案が、今ある講座の次の人か。講座名と回が同じなら、そこへ足せる */
import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { Assignment, Project, ProjectSummary } from '../types/contract';

/** 用紙の読み取りと手打ちの、空白・全角半角の違いは見ない */
const plain = (text: string) => text.normalize('NFKC').replace(/\s+/g, '').toLowerCase();
export const courseTitle = (course: string, round: string | number) => `${course.trim()} 第${`${round}`.trim()}回`;

/** 同じ名前の講座。作業中の物、次に最近さわった物を先にする */
export function sameNamed(projects: ProjectSummary[], course: string, round: string): ProjectSummary[] {
  if (!course.trim() || !round.trim()) return [];
  const wanted = plain(courseTitle(course, round));
  return projects.filter((p) => plain(p.name) === wanted)
    .sort((a, b) => Number(a.completed) - Number(b.completed) || b.updated_at.localeCompare(a.updated_at));
}

export const sameAssignment = (project: Project, course: string, round: string): Assignment | undefined =>
  project.assignments.find((a) => plain(courseTitle(a.course, a.round)) === plain(courseTitle(course, round)));

export interface Same { project: Project; assignment: Assignment }

/** 足せる講座。on が false の間（用紙を読んでいる間など）は探さない */
export function useSameCourse(projects: ProjectSummary[], course: string, round: string, on: boolean): Same | null {
  const [found, setFound] = useState<Same | null>(null);
  const id = on ? sameNamed(projects, course, round)[0]?.id : undefined;
  useEffect(() => {
    if (!id) return;
    let alive = true;
    api.getProject(id).then((project) => {
      const assignment = sameAssignment(project, course, round);
      if (alive) setFound(assignment ? { project, assignment } : null);
    }).catch(() => { if (alive) setFound(null); });     // 確かめられなければ、今までどおり新しく作る
    return () => { alive = false; };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  return id && found?.project.id === id ? found : null;
}
