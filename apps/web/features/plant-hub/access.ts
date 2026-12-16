/** Who can open what is brief 230's decision. Until it merges, everything is open here; the server still refuses what
 *  it must (219 plant view, 223 visibility). 230 replaces `canOpen` with features/access's. */
export type CanOpen = (pageKey: string) => boolean;

export const canOpen: CanOpen = () => true;
