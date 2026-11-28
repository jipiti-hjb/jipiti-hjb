FROM intersystems/irishealth-community:latest-cd

ENV IRISINSTALLDIR=/usr/irissys
ENV PATH="${PATH}:${IRISINSTALLDIR}/bin"
ENV PYTHONPATH="${IRISINSTALLDIR}/lib/python"
ENV IRISNAMESPACE=USER
ENV IRISUSERNAME=SuperUser
ENV IRISPASSWORD=SYS

USER root

RUN mkdir -p /durable && chown irisowner:irisowner /durable -R && \
    mkdir -p /home/irisowner/dev && chown irisowner:irisowner /home/irisowner/dev -R

USER irisowner
WORKDIR /home/irisowner/dev

# CPF merge file to enable %Service_CallIn for embedded Python runtime
RUN printf "[Actions]\nModifyService:Name=%%Service_CallIn,Enabled=1,AutheEnabled=48\n" > /home/irisowner/dev/merge.cpf
ENV ISC_CPF_MERGE_FILE=/home/irisowner/dev/merge.cpf

COPY --chown=irisowner:irisowner bootstrap_iris.py /home/irisowner/dev/bootstrap_iris.py

# Enable CallIn service and unexpire passwords in initial image
RUN iris start IRIS quietly && \
    echo 'set p("Enabled")=1,p("AutheEnabled")=48 do ##class(Security.Services).Modify("%Service_CallIn",.p) do ##class(Security.Users).UnExpireUserPasswords("*") halt' | iris session IRIS -U %SYS && \
    iris stop IRIS quietly
