MODULE MainModule
    ! Synthetic RAPID module for tests
    PERS tooldata tGripper:=[TRUE,[[0,0,150],[1,0,0,0]],[5,[0,0,50],[1,0,0,0],0,0,0]];
    TASK PERS wobjdata wobjConveyor:=[FALSE,TRUE,"",[[1000,0,500],[1,0,0,0]],[[0,0,0],[1,0,0,0]]];
    CONST robtarget pHome:=[[600,0,800],[0,0,1,0],[0,0,0,0],[9E9,9E9,9E9,9E9,9E9,9E9]];
    VAR num nCount:=0;

    PROC main()
        ! cycle entry
        MoveJ pHome, v1000, fine, tGripper;
        WaitDI diPartPresent, 1;
        PickPart;
        PlacePart \Slot:=2;
        nCount := nCount + 1;
        TPWrite "Cycle done";
    ENDPROC

    PROC PickPart()
        MoveL Offs(pHome,0,0,-100), v500, z10, tGripper\WObj:=wobjConveyor;
        SetDO doGripperClose, 1;
        WaitDI diGripClosed, 1\MaxTime:=3;
        PulseDO\PLength:=0.2, doCycleDone;
        IF DInput(diVacuumOk) = 0 THEN
            Reset doGripperClose;
        ENDIF
    ENDPROC

    PROC PlacePart(\num Slot)
        MoveL pHome, v500, fine, tGripper;
        SetGO goPartType, 3;
        LogCycle;
    ENDPROC

    FUNC num CalcOffset(num slot)
        RETURN slot * 50;
    ENDFUNC

    TRAP trStop
        Stop;
    ENDTRAP
ENDMODULE
