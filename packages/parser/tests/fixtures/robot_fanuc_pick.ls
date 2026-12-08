/PROG  PICK_PART
/ATTR
OWNER		= MNEDITOR;
COMMENT		= "Pick from infeed";
PROG_SIZE	= 1412;
CREATE		= DATE 26-11-02  TIME 08:14:10;
MODIFIED	= DATE 26-11-20  TIME 16:02:44;
FILE_NAME	= ;
VERSION		= 0;
LINE_COUNT	= 14;
MEMORY_SIZE	= 1800;
PROTECT		= READ_WRITE;
TCD:  STACK_SIZE	= 0,
      TASK_PRIORITY	= 50,
      TIME_SLICE	= 0,
      BUSY_LAMP_OFF	= 0,
      ABORT_REQUEST	= 0,
      PAUSE_REQUEST	= 0;
DEFAULT_GROUP	= 1,*,*,*,*;
CONTROL_CODE	= 00000000 00000000;
/APPL
/MN
   1:  !Synthetic pick routine ;
   2:  UFRAME_NUM=1 ;
   3:  UTOOL_NUM=2 ;
   4:J P[1:Home] 100% FINE    ;
   5:  WAIT DI[101:PART_PRESENT]=ON    ;
   6:L P[2] 500mm/sec CNT50    ;
   7:  DO[102:GRIPPER_CLOSE]=ON ;
   8:  WAIT RI[1:GRIP_CLOSED]=ON TIMEOUT,LBL[99] ;
   9:  CALL CHECK_PART    ;
  10:  CALL PLACE_PART(1,2)    ;
  11:  RO[1:VACUUM]=ON ;
  12:  GO[3:PART_TYPE]=R[5] ;
  13:  IF DI[101:PART_PRESENT]=OFF,JMP LBL[99] ;
  14:  RUN HEARTBEAT ;
  15:C P[3]    
    :  P[4] 200mm/sec FINE    ;
  16:  LBL[99] ;
/POS
P[1:"Home"]{
   GP1:
	UF : 1, UT : 2,		CONFIG : 'N U T, 0, 0, 0',
	X =   800.000  mm,	Y =     0.000  mm,	Z =   900.000  mm,
	W =  -180.000 deg,	P =     0.000 deg,	R =     0.000 deg
};
/END
