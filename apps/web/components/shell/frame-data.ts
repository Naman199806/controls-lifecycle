"use client";
/** Brief 384: may the frame ask for its data yet? False on a page without the frame, before the session and the company
 *  are known, and for somebody with neither. True where sign-in is off. */
import { createContext, useContext } from "react";

export const FrameData = createContext(true);
export const useFrameData = () => useContext(FrameData);
